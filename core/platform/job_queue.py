from __future__ import annotations
import json
import uuid
from typing import Any, Callable

_TERMINAL = {"PASSED", "FAILED", "CANCELLED"}

class PostgresJobQueue:
    """Durable PostgreSQL queue with row locking, worker leases and no blind replay.

    Expired RUNNING jobs become INTERRUPTED. They are not silently re-queued because
    a worker may have completed a non-idempotent business action before crashing.
    Resume must be a separately reviewed operation using persisted step checkpoints.
    """
    def __init__(self, connection_factory: Callable[[], Any], lease_seconds: int = 90):
        self.connection_factory = connection_factory
        self.lease_seconds = max(15, min(int(lease_seconds), 3600))

    def enqueue(self, *, job_id: str, project_id: str, environment_id: str,
                payload: dict[str, Any], workflow_id: str | None = None,
                workflow_version: int | None = None, plan_id: str | None = None,
                priority: int = 100,
                idempotency_key: str | None = None, requested_by: str = "",
                max_attempts: int = 1) -> dict[str, Any]:
        if not 1 <= int(max_attempts) <= 10:
            raise ValueError("max_attempts must be between 1 and 10.")
        if (workflow_id is None) != (workflow_version is None):
            raise ValueError("workflow_id and workflow_version must be provided together.")
        if workflow_version is not None and int(workflow_version) < 1:
            raise ValueError("workflow_version must be positive.")
        encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False)
        with self.connection_factory() as conn:
            row = conn.execute(
                """
                INSERT INTO platform_jobs
                    (job_id, project_id, environment_id, workflow_id, workflow_version, plan_id,
                     payload, priority, idempotency_key, requested_by, max_attempts)
                VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s)
                ON CONFLICT (project_id, idempotency_key) DO NOTHING
                RETURNING *
                """,
                (job_id, project_id, environment_id, workflow_id, workflow_version, plan_id,
                 encoded, int(priority), idempotency_key, requested_by, int(max_attempts)),
            ).fetchone()
            if row is None and idempotency_key:
                row = conn.execute(
                    "SELECT * FROM platform_jobs WHERE project_id=%s AND idempotency_key=%s",
                    (project_id, idempotency_key),
                ).fetchone()
            if row is None:
                raise RuntimeError("Could not enqueue or retrieve the job.")
            if row["job_id"] == job_id:
                self._event(conn, job_id, "JOB_QUEUED", {"priority": int(priority)})
            return dict(row)

    def claim(self, worker_id: str) -> dict[str, Any] | None:
        if not worker_id.strip():
            raise ValueError("worker_id is required.")
        with self.connection_factory() as conn:
            candidate = conn.execute(
                """
                SELECT job_id FROM platform_jobs
                WHERE status='QUEUED' AND attempts < max_attempts
                ORDER BY priority ASC, queued_at ASC
                FOR UPDATE SKIP LOCKED
                LIMIT 1
                """
            ).fetchone()
            if candidate is None:
                return None
            job_id = candidate["job_id"]
            row = conn.execute(
                """
                UPDATE platform_jobs
                SET status='RUNNING', worker_id=%s, attempts=attempts+1,
                    started_at=COALESCE(started_at, NOW()),
                    heartbeat_at=NOW(),
                    lease_expires_at=NOW() + (%s * INTERVAL '1 second')
                WHERE job_id=%s AND status='QUEUED'
                RETURNING *
                """,
                (worker_id, self.lease_seconds, job_id),
            ).fetchone()
            if row is None:
                return None
            self._event(conn, job_id, "JOB_CLAIMED", {"worker_id": worker_id, "attempt": row["attempts"]})
            return dict(row)

    def heartbeat(self, job_id: str, worker_id: str) -> bool:
        with self.connection_factory() as conn:
            row = conn.execute(
                """
                UPDATE platform_jobs
                SET heartbeat_at=NOW(),
                    lease_expires_at=NOW() + (%s * INTERVAL '1 second')
                WHERE job_id=%s AND worker_id=%s AND status='RUNNING'
                RETURNING job_id
                """,
                (self.lease_seconds, job_id, worker_id),
            ).fetchone()
            return row is not None

    def finish(self, job_id: str, worker_id: str, status: str,
               summary: dict[str, Any] | None = None) -> bool:
        terminal = status.upper()
        if terminal not in _TERMINAL:
            raise ValueError(f"Invalid terminal job status: {status}.")
        encoded = json.dumps(summary or {}, ensure_ascii=False, allow_nan=False)
        with self.connection_factory() as conn:
            row = conn.execute(
                """
                UPDATE platform_jobs
                SET status=%s, summary=%s::jsonb, finished_at=NOW(),
                    worker_id=NULL, lease_expires_at=NULL, heartbeat_at=NOW()
                WHERE job_id=%s AND worker_id=%s AND status='RUNNING'
                RETURNING job_id
                """,
                (terminal, encoded, job_id, worker_id),
            ).fetchone()
            if row is None:
                return False
            self._event(conn, job_id, "JOB_" + terminal, summary or {})
            return True

    def record_event(self, job_id: str, event_type: str,
                     detail: dict[str, Any] | None = None) -> None:
        encoded = json.dumps(detail or {}, ensure_ascii=False, allow_nan=False)
        with self.connection_factory() as conn:
            self._event(conn, job_id, event_type, detail or {}, encoded=encoded)

    def reap_expired_leases(self) -> list[str]:
        """Mark crashed workers as INTERRUPTED; never automatically replay a workflow."""
        with self.connection_factory() as conn:
            rows = conn.execute(
                """
                UPDATE platform_jobs
                SET status='INTERRUPTED', finished_at=NOW(),
                    worker_id=NULL, lease_expires_at=NULL
                WHERE status='RUNNING' AND lease_expires_at < NOW()
                RETURNING job_id
                """
            ).fetchall()
            job_ids = [row["job_id"] for row in rows]
            for job_id in job_ids:
                self._event(conn, job_id, "JOB_LEASE_EXPIRED", {"recovery": "manual_review_required"})
            return job_ids

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self.connection_factory() as conn:
            row = conn.execute("SELECT * FROM platform_jobs WHERE job_id=%s", (job_id,)).fetchone()
            return dict(row) if row else None

    def start_step_execution(self, job_id: str, project_id: str,
                             event: dict[str, Any]) -> None:
        step_id = str(event.get("step_id") or "")
        system_id = str(event.get("system_id") or "")
        module_id = str(event.get("module_id") or "")
        attempt = int(event.get("attempt") or 1)
        if not all((step_id, system_id, module_id)) or attempt < 1:
            raise ValueError("Step execution requires step, system, module and positive attempt.")
        with self.connection_factory() as conn:
            conn.execute(
                """
                INSERT INTO platform_step_executions(
                    execution_id,job_id,project_id,step_id,system_id,module_id,
                    status,attempt,started_at,outputs
                ) VALUES (%s,%s,%s,%s,%s,%s,'RUNNING',%s,NOW(),'{}'::jsonb)
                ON CONFLICT(job_id,step_id,attempt) DO UPDATE SET
                    status='RUNNING',started_at=NOW(),finished_at=NULL,
                    duration_ms=NULL,message='',outputs='{}'::jsonb
                """,
                (str(uuid.uuid4()), job_id, project_id, step_id, system_id, module_id, attempt),
            )

    def finish_step_execution(self, job_id: str, project_id: str,
                              event: dict[str, Any]) -> None:
        step_id = str(event.get("step_id") or "")
        system_id = str(event.get("system_id") or "")
        module_id = str(event.get("module_id") or "")
        status = str(event.get("status") or "BLOCKED").upper()
        attempt = max(0, int(event.get("attempt") or 0))
        if not all((step_id, system_id, module_id)):
            raise ValueError("Step result requires step, system and module.")
        allowed = {"PASSED", "FAILED", "BLOCKED", "SKIPPED", "CANCELLED"}
        if status not in allowed:
            status = "BLOCKED"
        # Persist only output field names, never values. Values may include customer,
        # account or other confidential business data. Actual evidence lives separately.
        summary = {
            "output_keys": sorted(map(str, event.get("output_keys") or []))[:100],
            "evidence_types": sorted({
                str(item.get("type") or item.get("evidence_type") or "")
                for item in (event.get("evidence") or [])[:10]
                if isinstance(item, dict)
            }),
        }
        encoded = json.dumps(summary, ensure_ascii=False, allow_nan=False)
        message = str(event.get("message") or "")[:500]
        with self.connection_factory() as conn:
            conn.execute(
                """
                INSERT INTO platform_step_executions(
                    execution_id,job_id,project_id,step_id,system_id,module_id,
                    status,attempt,started_at,finished_at,duration_ms,message,outputs
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,NOW(),NOW(),%s,%s,%s::jsonb)
                ON CONFLICT(job_id,step_id,attempt) DO UPDATE SET
                    status=EXCLUDED.status,finished_at=NOW(),
                    duration_ms=EXCLUDED.duration_ms,message=EXCLUDED.message,
                    outputs=EXCLUDED.outputs
                """,
                (
                    str(uuid.uuid4()), job_id, project_id, step_id, system_id, module_id,
                    status, attempt, int(event.get("duration_ms") or 0), message, encoded,
                ),
            )

    @staticmethod
    def _event(conn: Any, job_id: str, event_type: str,
               detail: dict[str, Any], encoded: str | None = None) -> None:
        body = encoded or json.dumps(detail, ensure_ascii=False, allow_nan=False)
        conn.execute(
            "INSERT INTO platform_job_events(job_id, event_type, detail) VALUES (%s, %s, %s::jsonb)",
            (job_id, event_type, body),
        )

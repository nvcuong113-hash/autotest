from __future__ import annotations
import asyncio
import inspect
import json
import threading
from typing import Any, Callable
from core.platform.contracts import ExecutionStatus, WorkflowSpec
from core.platform.registry import validate_topology
from core.platform.workflow_engine import WorkflowEngine

class QueueWorker:
    """One-job worker for the durable platform queue.

    The handler is responsible for constructing environment-scoped adapters and
    executing the job payload. A lost lease is never treated as a successful finish.
    """
    def __init__(self, queue: Any, handler: Callable[[dict[str, Any]], Any],
                 worker_id: str, lease_seconds: int = 90,
                 poll_seconds: float = 2.0):
        if not worker_id.strip():
            raise ValueError("worker_id is required.")
        self.queue, self.handler, self.worker_id = queue, handler, worker_id
        self.lease_seconds = max(15, int(lease_seconds))
        self.poll_seconds = max(0.2, float(poll_seconds))

    def run_once(self) -> bool:
        job = self.queue.claim(self.worker_id)
        if job is None:
            return False
        job_id = str(job["job_id"])
        stop_heartbeat = threading.Event()
        lease_lost = threading.Event()

        def heartbeat_loop() -> None:
            interval = max(1.0, self.lease_seconds / 3)
            while not stop_heartbeat.wait(interval):
                try:
                    if not self.queue.heartbeat(job_id, self.worker_id):
                        lease_lost.set()
                        return
                except Exception:
                    # A transient DB error is not proof the lease is still owned.
                    lease_lost.set()
                    return

        heartbeat = threading.Thread(target=heartbeat_loop, name=f"lease-{job_id}", daemon=True)
        heartbeat.start()
        try:
            result = self.handler(job)
            if inspect.isawaitable(result):
                result = asyncio.run(result)
            if not isinstance(result, dict):
                raise TypeError("Job handler must return a result object.")
            if lease_lost.is_set():
                return True
            requested = str(result.get("status") or "FAILED").upper()
            terminal = "PASSED" if requested == "PASSED" else (
                "CANCELLED" if requested == "CANCELLED" else "FAILED"
            )
            summary = result.get("summary") if isinstance(result.get("summary"), dict) else {}
            self.queue.finish(job_id, self.worker_id, terminal, summary)
            return True
        except Exception as exc:
            if not lease_lost.is_set():
                self.queue.finish(job_id, self.worker_id, "FAILED", {
                    "error_type": type(exc).__name__,
                    "message": "Job handler failed; inspect authorized worker diagnostics.",
                })
            return True
        finally:
            stop_heartbeat.set()
            heartbeat.join(timeout=2)

    def run_forever(self, stop_event: threading.Event) -> None:
        while not stop_event.is_set():
            handled = self.run_once()
            if not handled:
                stop_event.wait(self.poll_seconds)


class _QueueObserver:
    def __init__(self, queue: Any, job_id: str, project_id: str):
        self.queue, self.job_id, self.project_id = queue, job_id, project_id

    def on_event(self, event: dict[str, Any]) -> None:
        event_type = str(event.get("event") or "WORKFLOW_EVENT")
        detail = {key: value for key, value in event.items() if key != "event"}
        self.queue.record_event(self.job_id, event_type.upper(), detail)
        if event_type == "step_started":
            self.queue.start_step_execution(self.job_id, self.project_id, detail)
        elif event_type in {"step_finished", "step_skipped"}:
            self.queue.finish_step_execution(self.job_id, self.project_id, detail)


class AdapterRuntime:
    """Adapters plus an optional async cleanup callback for browser/database sessions."""
    def __init__(self, adapters: dict[str, Any], close: Callable[[], Any] | None = None):
        self.adapters = adapters
        self.close = close


class WorkflowJobHandler:
    """Connect a claimed durable job to the multi-system workflow engine.

    adapter_factory(job, topology) must build environment-scoped UI/API/DB adapters.
    topology_loader(job) must load the project's registered systems and the selected
    environment endpoints. Both are injected so secrets and tenant access stay in the
    application service layer, not in the AI-generated workflow.
    """
    def __init__(self, queue: Any, topology_loader: Callable[[dict[str, Any]], dict[str, Any]],
                 adapter_factory: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]]):
        self.queue = queue
        self.topology_loader = topology_loader
        self.adapter_factory = adapter_factory

    async def __call__(self, job: dict[str, Any]) -> dict[str, Any]:
        raw_payload = job.get("payload") or {}
        payload = json.loads(raw_payload) if isinstance(raw_payload, str) else raw_payload
        if not isinstance(payload, dict) or not isinstance(payload.get("workflow"), dict):
            raise ValueError("Job payload must contain a workflow definition.")
        topology = self.topology_loader(job)
        validate_topology(topology)
        workflow = WorkflowSpec.from_dict(payload["workflow"])
        runtime = self.adapter_factory(job, topology)
        if inspect.isawaitable(runtime):
            runtime = await runtime
        if isinstance(runtime, AdapterRuntime):
            adapters, cleanup = runtime.adapters, runtime.close
        else:
            adapters, cleanup = runtime, None
        if not isinstance(adapters, dict):
            raise TypeError("adapter_factory must return a dict or AdapterRuntime.")
        engine = WorkflowEngine(
            adapters,
            observer=_QueueObserver(
                self.queue, str(job["job_id"]), str(job["project_id"])
            ),
        )
        modules = {
            system["system_id"]: {module["module_id"] for module in system.get("modules", [])}
            for system in topology["systems"]
        }
        try:
            result = await engine.run(
                workflow,
                initial_context=payload.get("context") or {},
                known_systems=set(modules),
                known_modules=modules,
            )
        finally:
            if cleanup is not None:
                closed = cleanup()
                if inspect.isawaitable(closed):
                    await closed
        counts = {
            status.value.lower(): sum(item.status == status for item in result.step_results.values())
            for status in (ExecutionStatus.PASSED, ExecutionStatus.FAILED,
                           ExecutionStatus.BLOCKED, ExecutionStatus.SKIPPED)
        }
        summary = {
            "workflow_id": workflow.workflow_id,
            "workflow_status": result.status.value,
            "step_count": len(result.step_results),
            "step_status_counts": counts,
            "steps": {
                key: {
                    "status": item.status.value,
                    "attempts": item.attempts,
                    "duration_ms": item.duration_ms,
                    "message": item.message[:300],
                }
                for key, item in result.step_results.items()
            },
        }
        return {
            "status": "PASSED" if result.status == ExecutionStatus.PASSED else "FAILED",
            "summary": summary,
        }

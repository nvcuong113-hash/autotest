from __future__ import annotations
import asyncio
import inspect
import threading
from typing import Any, Callable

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

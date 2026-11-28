from __future__ import annotations

import json
import os
import signal
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from core.pg_db import connect
from core.platform.job_queue import PostgresJobQueue
from core.platform.runtime import build_job_handler
from core.platform.worker import QueueWorker

STOP = threading.Event()
WORKER_ID = os.getenv("PLATFORM_WORKER_ID") or (
    "render-" + os.getenv("RENDER_INSTANCE_ID", socket.gethostname())
)
QUEUE = PostgresJobQueue(connect, lease_seconds=int(os.getenv("PLATFORM_WORKER_LEASE_SECONDS", "90")))
WORKER = QueueWorker(
    QUEUE,
    build_job_handler(QUEUE),
    worker_id=WORKER_ID,
    lease_seconds=int(os.getenv("PLATFORM_WORKER_LEASE_SECONDS", "90")),
    poll_seconds=float(os.getenv("PLATFORM_WORKER_POLL_SECONDS", "2")),
)


class HealthHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args: Any) -> None:
        return

    def _send(self, status: int, body: dict[str, Any]) -> None:
        data=json.dumps(body,ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type","application/json; charset=utf-8")
        self.send_header("Content-Length",str(len(data)))
        self.send_header("Cache-Control","no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        if self.path.split("?",1)[0] != "/health":
            self._send(404,{"error":"Not found"})
            return
        db_ok=False
        try:
            with connect() as conn:
                conn.execute("SELECT 1").fetchone()
            db_ok=True
        except Exception:
            pass
        alive=worker_thread.is_alive()
        self._send(200 if db_ok and alive else 503,{
            "ok":bool(db_ok and alive),
            "service":"autotest-platform-worker",
            "database_configured":bool(os.getenv("DATABASE_URL","").strip()),
            "database_ok":db_ok,
            "worker_alive":alive,
            "worker_id":WORKER_ID,
            "ui_state_changes_enabled":os.getenv("PLATFORM_ALLOW_UI_STATE_CHANGES","false").lower() in {"1","true","yes"},
            "api_writes_enabled":os.getenv("PLATFORM_ALLOW_API_WRITES","false").lower() in {"1","true","yes"},
        })


def _worker_loop() -> None:
    while not STOP.is_set():
        try:
            handled=WORKER.run_once()
            if not handled:
                STOP.wait(WORKER.poll_seconds)
        except Exception as exc:
            # Avoid logging job payloads, connection strings, or secret material.
            print(f"[PLATFORM_WORKER] queue poll failed: {type(exc).__name__}",flush=True)
            STOP.wait(max(2.0,WORKER.poll_seconds))


def _lease_reaper_loop() -> None:
    while not STOP.wait(30):
        try:
            expired=QUEUE.reap_expired_leases()
            if expired:
                print(f"[PLATFORM_WORKER] marked {len(expired)} expired jobs INTERRUPTED",flush=True)
        except Exception as exc:
            print(f"[PLATFORM_WORKER] lease reaper failed: {type(exc).__name__}",flush=True)


def _shutdown(*_args) -> None:
    STOP.set()


if __name__ == "__main__":
    if not os.getenv("DATABASE_URL","").strip():
        raise RuntimeError("DATABASE_URL is required for the platform worker.")
    with connect() as conn:
        versions={str(row["version"]) for row in conn.execute(
            "SELECT version FROM platform_schema_migrations"
        ).fetchall()}
    required={"0001_multi_system_platform","0002_platform_security_profiles_quality","0003_platform_scenario_definition"}
    if not required.issubset(versions):
        raise RuntimeError("Platform schema migrations are not fully applied.")
    signal.signal(signal.SIGTERM,_shutdown)
    signal.signal(signal.SIGINT,_shutdown)
    worker_thread=threading.Thread(target=_worker_loop,name="platform-queue-worker",daemon=True)
    reaper_thread=threading.Thread(target=_lease_reaper_loop,name="platform-lease-reaper",daemon=True)
    worker_thread.start()
    reaper_thread.start()
    port=int(os.getenv("PORT","10000"))
    server=ThreadingHTTPServer(("0.0.0.0",port),HealthHandler)
    server.daemon_threads=True
    print(f"[PLATFORM_WORKER] service ready; worker_id={WORKER_ID}",flush=True)
    try:
        server.serve_forever(poll_interval=0.5)
    finally:
        STOP.set()
        server.server_close()
        worker_thread.join(timeout=10)
        reaper_thread.join(timeout=3)

from __future__ import annotations

import json
import os
import re
from typing import Any

import psycopg

from core.pg_db import connect
from core.platform.adapters.api import APIConnection, RestAPIAdapter
from core.platform.adapters.basic import AssertionAdapter, WaitAdapter
from core.platform.adapters.database import ReadOnlyDatabaseAdapter
from core.platform.adapters.message import MessageEventAdapter
from core.platform.adapters.reconciliation import ReconciliationAdapter
from core.platform.adapters.ui import AsyncPlaywrightSessions, PlaywrightUIAdapter
from core.platform.contracts import PlatformValidationError, WorkflowSpec
from core.platform.worker import AdapterRuntime, WorkflowJobHandler


def _as_dict(value: Any) -> dict[str, Any]:
    if isinstance(value, str):
        value = json.loads(value)
    return value if isinstance(value, dict) else {}


def _secret_resolver(project_id: str):
    def resolve(secret_ref: str) -> str:
        with connect() as conn:
            row = conn.execute(
                """
                SELECT provider,external_key FROM platform_secret_references
                WHERE project_id=%s AND secret_ref=%s
                """,
                (project_id, secret_ref),
            ).fetchone()
        if not row:
            raise PlatformValidationError("Secret reference is not registered in this project.")
        if row["provider"] != "render_env":
            raise PlatformValidationError(
                f"Secret provider {row['provider']} is not configured in this worker."
            )
        external_key = str(row["external_key"] or "")
        if not re.fullmatch(r"[A-Z][A-Z0-9_]{1,127}", external_key):
            raise PlatformValidationError("Secret external key must be a valid environment variable name.")
        value = os.getenv(external_key, "")
        if not value:
            raise PlatformValidationError(f"Worker environment variable for {secret_ref} is not configured.")
        return value
    return resolve


def load_job_topology(job: dict[str, Any]) -> dict[str, Any]:
    payload = _as_dict(job.get("payload"))
    snapshot = _as_dict(payload.get("environment_snapshot"))
    project_id = str(job["project_id"])
    environment_id = str(job["environment_id"])
    workflow = WorkflowSpec.from_dict(_as_dict(payload.get("workflow")))
    with connect() as conn:
        env = conn.execute(
            """
            SELECT environment_type,status FROM platform_environments
            WHERE project_id=%s AND environment_id=%s
            """,
            (project_id, environment_id),
        ).fetchone()
        if not env or env["status"] != "ACTIVE":
            raise PlatformValidationError("Selected environment is no longer active.")
        systems_rows = conn.execute(
            """
            SELECT s.system_id,s.name,s.system_type,m.module_id,m.name AS module_name,
                   m.description AS module_description
            FROM platform_systems s
            LEFT JOIN platform_modules m
              ON m.project_id=s.project_id AND m.system_id=s.system_id
            WHERE s.project_id=%s
            ORDER BY s.system_id,m.module_id
            """,
            (project_id,),
        ).fetchall()
    systems: dict[str, dict[str, Any]] = {}
    for row in systems_rows:
        sid = str(row["system_id"])
        item = systems.setdefault(sid, {
            "system_id": sid, "name": row["name"],
            "system_type": row["system_type"], "modules": [],
        })
        if row["module_id"]:
            item["modules"].append({
                "module_id": row["module_id"], "name": row["module_name"],
                "description": row["module_description"] or "",
            })
    expected = set(workflow.system_ids)
    missing = expected - set(systems)
    if missing:
        raise PlatformValidationError(f"Workflow references unregistered systems: {sorted(missing)}.")
    connections = {}
    for sid in workflow.system_ids:
        item = _as_dict(snapshot.get(sid))
        if not item:
            raise PlatformValidationError(f"Environment snapshot is missing system {sid}.")
        connections[sid] = item
    return {
        "systems": [systems[sid] for sid in workflow.system_ids],
        "environments": [{
            "environment_id": environment_id,
            "environment_type": str(env["environment_type"]),
            "systems": connections,
        }],
        "environment_type": str(env["environment_type"]),
    }


class _DatabaseDispatchAdapter:
    def __init__(self, adapters: dict[str, ReadOnlyDatabaseAdapter]):
        self.adapters = adapters

    async def execute(self, step, context):
        adapter = self.adapters.get(step.system_id)
        if adapter is None:
            from core.platform.contracts import ExecutionStatus, StepResult
            return StepResult(step.step_id, ExecutionStatus.BLOCKED,
                              message="No read-only database query catalog is configured for this system.")
        return await adapter.execute(step, context)


class _MessageAdapter:
    """No broker is enabled until an approved reader plugin is configured."""
    async def execute(self, step, context):
        return await MessageEventAdapter({}).execute(step, context)


def build_job_handler(queue) -> WorkflowJobHandler:
    def topology_loader(job):
        return load_job_topology(job)

    async def adapter_factory(job, topology):
        payload = _as_dict(job.get("payload"))
        snapshot = _as_dict(payload.get("environment_snapshot"))
        workflow = WorkflowSpec.from_dict(_as_dict(payload.get("workflow")))
        project_id = str(job["project_id"])
        resolve_secret = _secret_resolver(project_id)
        environment_type = str(topology.get("environment_type") or "").upper()
        non_production = environment_type in {"DEV", "SIT", "UAT", "STAGING"}

        api_connections = {}
        database_adapters = {}
        ui_base_urls = {}
        ui_profiles = {}
        storage_states = {}

        for system_id in workflow.system_ids:
            connection = _as_dict(snapshot.get(system_id))
            settings = _as_dict(connection.get("settings"))
            api_settings = _as_dict(settings.get("api"))
            db_settings = _as_dict(settings.get("database"))
            base_url = str(connection.get("base_url") or "")
            allowed_hosts = tuple(map(str, connection.get("allowed_hosts") or []))
            api_connections[system_id] = APIConnection(
                base_url=base_url,
                allowed_hosts=allowed_hosts,
                default_headers=_as_dict(api_settings.get("default_headers")),
                secret_ref=str(connection.get("secret_ref") or ""),
                secret_header=str(api_settings.get("secret_header") or "Authorization"),
                secret_prefix=str(api_settings.get("secret_prefix", "Bearer ")),
            )

            query_catalog = _as_dict(db_settings.get("query_catalog"))
            if query_catalog:
                db_secret_ref = str(db_settings.get("secret_ref") or "")
                if not db_secret_ref:
                    raise PlatformValidationError(
                        f"Database query catalog for {system_id} requires database.secret_ref."
                    )
                dsn = resolve_secret(db_secret_ref)
                def make_connection(_sid, _dsn=dsn):
                    return psycopg.connect(
                        _dsn, connect_timeout=10,
                        options="-c default_transaction_read_only=on",
                    )
                database_adapters[system_id] = ReadOnlyDatabaseAdapter(
                    make_connection, {str(k): str(v) for k, v in query_catalog.items()},
                    row_limit=int(db_settings.get("row_limit", 500)),
                    statement_timeout_ms=int(db_settings.get("statement_timeout_ms", 5000)),
                )

        ui_systems = [
            step.system_id for step in workflow.steps if step.adapter == "ui"
        ]
        ui_systems = list(dict.fromkeys(ui_systems))
        sessions = None
        ui_adapter = None
        if ui_systems:
            for system_id in ui_systems:
                profile_version_id = workflow.profile_versions.get(system_id)
                if not profile_version_id:
                    raise PlatformValidationError(f"Workflow has no pinned profile version for {system_id}.")
                with connect() as conn:
                    profile_row = conn.execute(
                        """
                        SELECT definition FROM platform_application_profiles
                        WHERE project_id=%s AND system_id=%s AND profile_version_id=%s
                          AND status='APPROVED'
                        """,
                        (project_id, system_id, profile_version_id),
                    ).fetchone()
                    page_rows = conn.execute(
                        "SELECT page_id,route,name FROM platform_profile_pages WHERE profile_version_id=%s",
                        (profile_version_id,),
                    ).fetchall()
                    target_rows = conn.execute(
                        """
                        SELECT page_id,target_id,locator_strategy,locator_value,locator_name,verified
                        FROM platform_semantic_targets
                        WHERE project_id=%s AND profile_version_id=%s AND verified=TRUE
                        """,
                        (project_id, profile_version_id),
                    ).fetchall()
                if not profile_row:
                    raise PlatformValidationError(f"Approved profile version not found for {system_id}.")
                profile = _as_dict(profile_row["definition"])
                profile["pages"] = _as_dict(profile.get("pages"))
                profile["shared_targets"] = _as_dict(profile.get("shared_targets"))
                profile["policies"] = _as_dict(profile.get("policies"))
                profile["policies"]["require_verified_targets"] = True
                for page in page_rows:
                    profile["pages"][str(page["page_id"])] = {
                        **_as_dict(profile["pages"].get(str(page["page_id"]))),
                        "path": str(page["route"]),
                        "name": str(page["name"] or ""),
                        "targets": _as_dict(_as_dict(profile["pages"].get(str(page["page_id"]))).get("targets")),
                    }
                for target in target_rows:
                    definition = {
                        "by": str(target["locator_strategy"]),
                        "value": str(target["locator_value"]),
                        "name": str(target["locator_name"] or "") or None,
                        "exact": True,
                        "verified": bool(target["verified"]),
                    }
                    page_id = str(target["page_id"])
                    if page_id in profile["pages"]:
                        profile["pages"][page_id]["targets"][str(target["target_id"])] = definition
                ui_profiles[system_id] = profile
                ui_base_urls[system_id] = str(_as_dict(snapshot.get(system_id)).get("base_url") or "")
                storage_ref = str(profile.get("storage_state_secret_ref") or "")
                if storage_ref:
                    state = json.loads(resolve_secret(storage_ref))
                    if not isinstance(state, dict):
                        raise PlatformValidationError("Playwright storage state secret must contain a JSON object.")
                    storage_states[system_id] = state
            sessions = await AsyncPlaywrightSessions(
                ui_base_urls, headless=True, storage_states=storage_states
            ).start()
            ui_adapter = PlaywrightUIAdapter(
                pages=sessions.pages,
                profiles=ui_profiles,
                base_urls=ui_base_urls,
                allow_state_changes=(
                    non_production and os.getenv("PLATFORM_ALLOW_UI_STATE_CHANGES", "false").lower() in {"1","true","yes"}
                ),
            )

        adapters = {
            "assertion": AssertionAdapter(),
            "wait": WaitAdapter(),
            "reconciliation": ReconciliationAdapter(),
            "message": _MessageAdapter(),
            "api": RestAPIAdapter(
                api_connections, secret_resolver=resolve_secret,
                allow_write=(
                    non_production and os.getenv("PLATFORM_ALLOW_API_WRITES", "false").lower() in {"1","true","yes"}
                ),
            ),
            "database": _DatabaseDispatchAdapter(database_adapters),
        }
        if ui_adapter is not None:
            adapters["ui"] = ui_adapter
        return AdapterRuntime(adapters, close=sessions.close if sessions else None)

    return WorkflowJobHandler(queue, topology_loader, adapter_factory)

from __future__ import annotations
from typing import Any
from urllib.parse import urlparse
from core.platform.contracts import PlatformValidationError, assert_no_embedded_secrets

def validate_topology(topology: dict[str, Any]) -> dict[str, Any]:
    """Validate multi-system/module topology and environment-specific endpoints."""
    if not isinstance(topology, dict):
        raise PlatformValidationError("Topology must be an object.")
    assert_no_embedded_secrets(topology)
    systems, environments = topology.get("systems"), topology.get("environments")
    if not isinstance(systems, list) or not systems:
        raise PlatformValidationError("Declare at least one system.")
    if not isinstance(environments, list) or not environments:
        raise PlatformValidationError("Declare at least one environment.")
    system_ids: set[str] = set()
    module_index: dict[str, set[str]] = {}
    for system in systems:
        sid = str(system.get("system_id") or "").strip()
        if not sid or sid in system_ids:
            raise PlatformValidationError(f"Empty or duplicate system_id: {sid}.")
        system_ids.add(sid)
        modules = system.get("modules") or []
        if not isinstance(modules, list):
            raise PlatformValidationError(f"modules for {sid} must be an array.")
        mids = [str(item.get("module_id") or "").strip() for item in modules]
        if not all(mids) or len(mids) != len(set(mids)):
            raise PlatformValidationError(f"Empty or duplicate module_id in {sid}.")
        module_index[sid] = set(mids)
    environment_ids: set[str] = set()
    for env in environments:
        eid = str(env.get("environment_id") or "").strip()
        if not eid or eid in environment_ids:
            raise PlatformValidationError(f"Empty or duplicate environment_id: {eid}.")
        environment_ids.add(eid)
        connections = env.get("systems") or {}
        if not isinstance(connections, dict):
            raise PlatformValidationError(f"systems for {eid} must be an object.")
        unknown = set(connections) - system_ids
        if unknown:
            raise PlatformValidationError(f"Unknown systems in {eid}: {sorted(unknown)}.")
        for sid, connection in connections.items():
            parsed = urlparse(str(connection.get("base_url") or ""))
            if parsed.scheme not in {"https", "http"} or not parsed.hostname:
                raise PlatformValidationError(f"Invalid base_url for {eid}/{sid}.")
            if parsed.scheme != "https" and parsed.hostname not in {"localhost", "127.0.0.1"}:
                raise PlatformValidationError("Remote environments must use HTTPS.")
            hosts = connection.get("allowed_hosts") or [parsed.hostname]
            if parsed.hostname not in hosts:
                raise PlatformValidationError(f"{parsed.hostname} is not in allowed_hosts.")
            if any(connection.get(key) for key in ("secret", "password", "token", "api_key")):
                raise PlatformValidationError("Never store secret values in topology; use secret_ref.")
            ref = connection.get("secret_ref")
            if ref and not str(ref).startswith("secret://"):
                raise PlatformValidationError("secret_ref must use secret://...")
    return {
        "system_count": len(system_ids),
        "module_count": sum(len(value) for value in module_index.values()),
        "environment_count": len(environment_ids),
        "system_ids": sorted(system_ids),
        "environment_ids": sorted(environment_ids),
    }

def validate_step_targets(step: dict[str, Any], topology: dict[str, Any]) -> None:
    systems = {item["system_id"]: item for item in topology.get("systems", [])}
    sid = str(step.get("system_id") or "")
    if sid not in systems:
        raise PlatformValidationError(f"Unknown system: {sid}.")
    module_ids = {str(item.get("module_id") or "") for item in systems[sid].get("modules", [])}
    mid = str(step.get("module_id") or "")
    if mid not in module_ids:
        raise PlatformValidationError(f"Module {mid} does not belong to {sid}.")

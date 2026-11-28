from __future__ import annotations
import json
from typing import Any
from core.ai_provider import get_ai_provider
from core.platform.contracts import PlatformValidationError, WorkflowSpec
from core.platform.registry import validate_topology, validate_step_targets
from core.platform.workflow_engine import validate_workflow

WORKFLOW_SCHEMA = {
    "type": "object",
    "properties": {
        "workflow_id": {"type": "string"}, "project_id": {"type": "string"},
        "name": {"type": "string"}, "system_ids": {"type": "array", "items": {"type": "string"}},
        "profile_versions": {"type": "object", "additionalProperties": {"type": "string"}},
        "max_concurrency": {"type": "integer"}, "fail_fast": {"type": "boolean"},
        "steps": {"type": "array", "items": {"type": "object", "properties": {
            "step_id": {"type": "string"}, "system_id": {"type": "string"},
            "module_id": {"type": "string"}, "adapter": {"type": "string"},
            "action": {"type": "string"}, "target": {"type": "string"},
            "depends_on": {"type": "array", "items": {"type": "string"}},
            "inputs": {"type": "object"}, "assertions": {"type": "array", "items": {"type": "object"}},
            "run_if": {"type": "string"}, "idempotent": {"type": "boolean"},
            "max_retries": {"type": "integer"}, "timeout_seconds": {"type": "integer"},
            "description": {"type": "string"}
        }, "required": ["step_id", "system_id", "module_id", "adapter", "action", "depends_on", "inputs"]}}
    }, "required": ["workflow_id", "project_id", "name", "steps"]
}

def draft_workflow(request: str, topology: dict[str, Any],
                   approved_targets: dict[str, list[str]] | None = None,
                   requirement_context: list[dict[str, Any]] | None = None) -> WorkflowSpec:
    """Generate a constrained draft; never approve or execute AI output implicitly."""
    if not str(request).strip():
        raise ValueError("Provide a business workflow description.")
    summary = validate_topology(topology)
    systems = [{
        "system_id": item["system_id"],
        "name": item.get("name", ""),
        "modules": item.get("modules", []),
        "approved_profile_version_id": item.get("approved_profile_version_id", ""),
    } for item in topology["systems"]]
    prompt = {
        "task": "Design a draft dependency-aware cross-system end-to-end test workflow.",
        "request": request,
        "systems": systems,
        "summary": summary,
        "approved_semantic_targets": approved_targets or {},
        "bind_each_UI_system_to_its_approved_profile_version": True,
        "requirements": requirement_context or [],
        "rules": [
            "Use only declared systems and modules.",
            "Never invent URLs, endpoints, selectors, CSS, XPath, credentials or secret values.",
            "UI targets must exist in approved_semantic_targets for that system.",
            "If evidence or expected business behavior is absent, state the gap; do not invent it.",
            "Only idempotent steps may be retried. State-changing actions default to no retry.",
            "Use explicit dependencies and step output references for cross-system data handoff.",
            "Return a DRAFT only; never claim execution or verification.",
            "Never include secrets; use separately configured secret references.",
        ],
    }
    generated = get_ai_provider().generate_json(
        json.dumps(prompt, ensure_ascii=False), WORKFLOW_SCHEMA, 8192
    )
    if not isinstance(generated, dict):
        raise PlatformValidationError("AI did not return a workflow object.")
    workflow = WorkflowSpec.from_dict(generated)
    # The profile binding is frozen at draft time so a later mapping change cannot
    # silently alter what this workflow was designed against.
    profile_versions = dict(workflow.profile_versions)
    system_profiles = {
        item["system_id"]: str(item.get("approved_profile_version_id") or "")
        for item in topology["systems"]
    }
    for step in workflow.steps:
        if step.adapter == "ui":
            supplied = profile_versions.get(step.system_id)
            expected = system_profiles.get(step.system_id, "")
            if supplied and expected and supplied != expected:
                raise PlatformValidationError(
                    f"Workflow profile version does not match topology for {step.system_id}."
                )
            if not supplied and expected:
                profile_versions[step.system_id] = expected
    if profile_versions != workflow.profile_versions:
        from dataclasses import replace
        workflow = replace(workflow, profile_versions=profile_versions)
    known_systems = {item["system_id"] for item in topology["systems"]}
    known_modules = {
        item["system_id"]: {module["module_id"] for module in item.get("modules", [])}
        for item in topology["systems"]
    }
    validate_workflow(workflow, known_systems, known_modules)
    for step in workflow.steps:
        validate_step_targets({"system_id": step.system_id, "module_id": step.module_id}, topology)
        if step.adapter == "ui" and step.target:
            approved = set((approved_targets or {}).get(step.system_id, []))
            if step.target not in approved:
                raise PlatformValidationError(
                    f"Unverified UI target proposed: {step.system_id}.{step.target}."
                )
    return workflow

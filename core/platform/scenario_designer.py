from __future__ import annotations
import hashlib
import json
from typing import Any
from core.ai_provider import get_ai_provider
from core.platform.contracts import PlatformValidationError
from core.platform.registry import validate_topology

SCENARIO_SCHEMA = {
    "type": "object",
    "properties": {
        "scenarios": {"type": "array", "items": {"type": "object", "properties": {
            "title": {"type": "string"},
            "objective": {"type": "string"},
            "scenario_type": {"type": "string"},
            "requirement_ids": {"type": "array", "items": {"type": "string"}},
            "systems": {"type": "array", "items": {"type": "object", "properties": {
                "system_id": {"type": "string"}, "module_id": {"type": "string"}
            }, "required": ["system_id", "module_id"]}},
            "actor": {"type": "string"},
            "preconditions": {"type": "array", "items": {"type": "string"}},
            "test_intent": {"type": "string"},
            "expected_outcomes": {"type": "array", "items": {"type": "string"}},
            "test_data_needs": {"type": "array", "items": {"type": "string"}},
            "risk": {"type": "string"}
        }, "required": ["title", "objective", "scenario_type", "requirement_ids", "systems", "test_intent"]}}
    }, "required": ["scenarios"]
}
_ALLOWED_TYPES = {
    "positive", "negative", "boundary", "authorization", "integration",
    "state_transition", "exception", "regression", "performance",
}

def design_scenarios(requirements: list[dict[str, Any]],
                     topology: dict[str, Any]) -> list[dict[str, Any]]:
    """Design traceable scenario drafts grounded in supplied requirements and topology."""
    if not requirements:
        return []
    validate_topology(topology)
    req_by_id = {
        str(item.get("req_key") or item.get("requirement_id") or ""): item
        for item in requirements
    }
    if "" in req_by_id:
        raise PlatformValidationError("Every requirement must have a stable req_key/requirement_id.")
    systems = {
        system["system_id"]: {module["module_id"] for module in system.get("modules", [])}
        for system in topology["systems"]
    }
    system_context = [
        {"system_id": item["system_id"], "name": item.get("name", ""),
         "modules": item.get("modules", [])}
        for item in topology["systems"]
    ]
    provider = get_ai_provider()
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    batches = [requirements[index:index + 8] for index in range(0, len(requirements), 8)]
    for index, batch in enumerate(batches, start=1):
        allowed_req_ids = {
            str(item.get("req_key") or item.get("requirement_id") or "") for item in batch
        }
        prompt = {
            "task": "Design comprehensive software test scenarios for a multi-system business process.",
            "batch": f"{index}/{len(batches)}",
            "requirements": batch,
            "declared_systems_and_modules": system_context,
            "coverage_guidance": [
                "Cover positive, negative, boundary, authorization, integration, state transition and exception conditions where evidence supports them.",
                "Identify scenarios crossing systems when the supplied requirements describe hand-offs or shared business records.",
                "Do not fabricate business rules, actor roles, statuses, thresholds or expected outcomes.",
                "Every scenario must reference one or more supplied requirement identifiers.",
                "Each system/module pair must exist in the supplied topology.",
                "Use one scenario for one coherent business intent; avoid duplicate scenarios.",
                "Return concise Vietnamese when source requirements are Vietnamese.",
                "Scenario output is a DRAFT and needs business review before execution.",
            ],
        }
        data = provider.generate_json(
            json.dumps(prompt, ensure_ascii=False), SCENARIO_SCHEMA, 8192
        )
        items = data.get("scenarios", []) if isinstance(data, dict) else []
        if not isinstance(items, list):
            raise PlatformValidationError("AI scenario response must contain a scenarios array.")
        for item in items:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            req_ids = list(dict.fromkeys(str(value) for value in item.get("requirement_ids", [])))
            if not title or not req_ids or set(req_ids) - allowed_req_ids:
                raise PlatformValidationError("Scenario has a missing title or references an unknown requirement.")
            scenario_type = str(item.get("scenario_type") or "").lower()
            if scenario_type not in _ALLOWED_TYPES:
                raise PlatformValidationError(f"Unsupported scenario_type: {scenario_type}.")
            declared_systems = []
            for pair in item.get("systems") or []:
                sid, mid = str(pair.get("system_id") or ""), str(pair.get("module_id") or "")
                if sid not in systems or mid not in systems[sid]:
                    raise PlatformValidationError(f"AI scenario references unknown system/module: {sid}/{mid}.")
                declared_systems.append({"system_id": sid, "module_id": mid})
            if not declared_systems:
                raise PlatformValidationError("Scenario must identify at least one declared system/module.")
            normalized = {
                "scenario_id": "SC-" + hashlib.sha256(
                    ("|".join(sorted(req_ids)) + "|" + title + "|" + scenario_type).encode("utf-8")
                ).hexdigest()[:12].upper(),
                "title": title,
                "objective": str(item.get("objective") or ""),
                "scenario_type": scenario_type,
                "requirement_ids": req_ids,
                "systems": declared_systems,
                "actor": str(item.get("actor") or ""),
                "preconditions": item.get("preconditions") if isinstance(item.get("preconditions"), list) else [],
                "test_intent": str(item.get("test_intent") or ""),
                "expected_outcomes": item.get("expected_outcomes") if isinstance(item.get("expected_outcomes"), list) else [],
                "test_data_needs": item.get("test_data_needs") if isinstance(item.get("test_data_needs"), list) else [],
                "risk": str(item.get("risk") or ""),
                "source_refs": sorted({
                    str(req_by_id[rid].get("source_ref") or "")
                    for rid in req_ids if req_by_id[rid].get("source_ref")
                }),
                "status": "DRAFT",
            }
            if not normalized["test_intent"]:
                raise PlatformValidationError(f"Scenario {title} has no test intent.")
            if normalized["scenario_id"] not in seen:
                seen.add(normalized["scenario_id"])
                result.append(normalized)
    return result

from __future__ import annotations
from collections import defaultdict
from typing import Any

def select_regression_cases(change: dict[str, Any],
                            requirements: list[dict[str, Any]],
                            scenarios: list[dict[str, Any]],
                            test_cases: list[dict[str, Any]]) -> dict[str, Any]:
    """Select impacted cases using explicit traceability links only.

    No semantic inference is made. Missing dependency metadata is reported as a
    coverage gap instead of silently expanding or shrinking the regression suite.
    """
    change_type = str(change.get("type") or "").lower()
    changed_id = str(change.get("entity_id") or "")
    if not change_type or not changed_id:
        raise ValueError("A change type and entity_id are required.")

    scenario_requirements: dict[str, set[str]] = defaultdict(set)
    for scenario in scenarios:
        sid = str(scenario.get("scenario_id") or scenario.get("id") or "")
        for req_id in scenario.get("requirement_ids") or []:
            scenario_requirements[sid].add(str(req_id))

    requirement_to_scenarios: dict[str, set[str]] = defaultdict(set)
    for sid, req_ids in scenario_requirements.items():
        for req_id in req_ids:
            requirement_to_scenarios[req_id].add(sid)

    impact_requirements: set[str] = set()
    impact_scenarios: set[str] = set()
    impact_systems: set[str] = set()
    impact_modules: set[tuple[str, str]] = set()
    impact_pages: set[tuple[str, str]] = set()
    impact_targets: set[tuple[str, str, str]] = set()
    impact_api_contracts: set[str] = set()
    impact_data_schemas: set[str] = set()

    if change_type == "requirement":
        impact_requirements.add(changed_id)
        impact_scenarios |= requirement_to_scenarios.get(changed_id, set())
    elif change_type == "scenario":
        impact_scenarios.add(changed_id)
        impact_requirements |= scenario_requirements.get(changed_id, set())
    elif change_type == "system":
        impact_systems.add(changed_id)
    elif change_type == "module":
        system_id = str(change.get("system_id") or "")
        if not system_id:
            raise ValueError("A module change requires system_id.")
        impact_modules.add((system_id, changed_id))
    elif change_type == "profile":
        system_id = str(change.get("system_id") or "")
        if not system_id:
            raise ValueError("profile change requires system_id.")
        impact_systems.add(system_id)
    elif change_type == "page":
        system_id = str(change.get("system_id") or "")
        if not system_id:
            raise ValueError("page change requires system_id.")
        impact_pages.add((system_id, changed_id))
    elif change_type == "semantic_target":
        system_id = str(change.get("system_id") or "")
        page_id = str(change.get("page_id") or "")
        if not system_id or not page_id:
            raise ValueError("semantic_target change requires system_id and page_id.")
        impact_targets.add((system_id, page_id, changed_id))
    elif change_type == "api_contract":
        impact_api_contracts.add(changed_id)
    elif change_type == "data_schema":
        impact_data_schemas.add(changed_id)
    else:
        raise ValueError(f"Unsupported change type: {change_type}.")

    selected = []
    untraceable = []
    for case in test_cases:
        case_id = str(case.get("case_key") or case.get("id") or "")
        req_ids = set(map(str, case.get("requirement_ids") or ([case["req_key"]] if case.get("req_key") else [])))
        scenario_id = str(case.get("scenario_id") or "")
        systems = set(map(str, case.get("system_ids") or []))
        modules = {
            (str(item.get("system_id") or ""), str(item.get("module_id") or ""))
            for item in case.get("modules") or []
        }
        target_refs = {
            (str(item.get("system_id") or ""), str(item.get("page_id") or ""), str(item.get("target_id") or ""))
            for item in case.get("targets") or []
        }
        api_refs = set(map(str, case.get("api_contract_ids") or []))
        data_refs = set(map(str, case.get("data_schema_ids") or []))
        page_refs = {
            (str(item.get("system_id") or ""), str(item.get("page_id") or ""))
            for item in case.get("pages") or []
        }
        reasons = []
        if req_ids & impact_requirements:
            reasons.append("linked_requirement_changed")
        if scenario_id in impact_scenarios:
            reasons.append("linked_scenario_changed")
        if systems & impact_systems:
            reasons.append("uses_changed_system")
        if modules & impact_modules:
            reasons.append("uses_changed_module")
        if target_refs & impact_targets:
            reasons.append("uses_changed_semantic_target")
        if page_refs & impact_pages or any(
            (system_id, page_id) in impact_pages for system_id, page_id, _ in target_refs
        ):
            reasons.append("uses_changed_page")
        if api_refs & impact_api_contracts:
            reasons.append("uses_changed_api_contract")
        if data_refs & impact_data_schemas:
            reasons.append("uses_changed_data_schema")
        if reasons:
            selected.append({
                "case_id": case_id,
                "priority": str(case.get("priority") or "MEDIUM"),
                "reasons": sorted(set(reasons)),
            })
        elif not req_ids and not scenario_id and not systems and not modules and not target_refs and not page_refs and not api_refs and not data_refs:
            untraceable.append(case_id)

    selected.sort(key=lambda item: (
        {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}.get(item["priority"].upper(), 4),
        item["case_id"],
    ))
    return {
        "change": {"type": change_type, "entity_id": changed_id},
        "selected_case_count": len(selected),
        "selected_cases": selected,
        "untraceable_case_ids": sorted(untraceable),
        "impact_requirement_ids": sorted(impact_requirements),
        "impact_scenario_ids": sorted(impact_scenarios),
        "impact_system_ids": sorted(impact_systems),
        "impact_page_refs": sorted([list(item) for item in impact_pages]),
        "impact_target_refs": sorted([list(item) for item in impact_targets]),
    }

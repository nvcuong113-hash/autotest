from __future__ import annotations
from collections import defaultdict
from typing import Any

def build_requirement_coverage(requirements: list[dict[str, Any]],
                                scenarios: list[dict[str, Any]],
                                test_cases: list[dict[str, Any]]) -> dict[str, Any]:
    """Report traceability gaps without inventing requirement coverage."""
    scenario_ids: dict[str, set[str]] = defaultdict(set)
    case_ids: dict[str, set[str]] = defaultdict(set)
    for scenario in scenarios:
        sid = str(scenario.get("scenario_id") or scenario.get("id") or "")
        for rid in scenario.get("requirement_ids") or []:
            scenario_ids[str(rid)].add(sid)
    for case in test_cases:
        cid = str(case.get("case_key") or case.get("id") or "")
        requirement_ids = case.get("requirement_ids") or ([case["req_key"]] if case.get("req_key") else [])
        for rid in requirement_ids:
            case_ids[str(rid)].add(cid)
    rows = []
    for requirement in requirements:
        rid = str(requirement.get("req_key") or requirement.get("requirement_id") or "")
        rows.append({
            "requirement_id": rid,
            "scenario_ids": sorted(scenario_ids[rid]),
            "test_case_ids": sorted(case_ids[rid]),
            "covered": bool(case_ids[rid]),
            "has_scenario": bool(scenario_ids[rid]),
            "source_ref": str(requirement.get("source_ref") or ""),
        })
    total = len(rows)
    covered = sum(row["covered"] for row in rows)
    return {
        "total_requirements": total,
        "covered_requirements": covered,
        "coverage_percent": round(100 * covered / total, 2) if total else 0.0,
        "uncovered_requirement_ids": [row["requirement_id"] for row in rows if not row["covered"]],
        "orphan_test_case_ids": sorted(
            str(case.get("case_key") or case.get("id") or "")
            for case in test_cases if not (case.get("requirement_ids") or case.get("req_key"))
        ),
        "rows": rows,
    }

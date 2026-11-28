from __future__ import annotations
from typing import Any

_TERMINAL_PASS = {"PASSED", "PASS"}
_TERMINAL_FAIL = {"FAILED", "FAIL"}
_NONPASS = {"BLOCKED", "SKIPPED", "CANCELLED", "NOT_RUN"}

def summarize_quality(step_results: list[dict[str, Any]],
                      defects: list[dict[str, Any]],
                      coverage: dict[str, Any] | None = None) -> dict[str, Any]:
    """Produce conservative quality summary; incomplete execution is never a PASS."""
    counts = {"passed": 0, "failed": 0, "blocked": 0, "skipped": 0, "not_run": 0}
    for item in step_results:
        status = str(item.get("status") or "NOT_RUN").upper()
        if status in _TERMINAL_PASS:
            counts["passed"] += 1
        elif status in _TERMINAL_FAIL:
            counts["failed"] += 1
        elif status == "BLOCKED":
            counts["blocked"] += 1
        elif status in {"SKIPPED", "CANCELLED"}:
            counts["skipped"] += 1
        else:
            counts["not_run"] += 1

    open_defects = [
        item for item in defects
        if str(item.get("status") or "OPEN").upper() not in {"CLOSED", "REJECTED"}
    ]
    critical = sum(str(item.get("severity") or "").upper() == "CRITICAL" for item in open_defects)
    high = sum(str(item.get("severity") or "").upper() == "HIGH" for item in open_defects)
    total = len(step_results)
    completed = counts["passed"] + counts["failed"]
    completion = round(completed * 100 / total, 2) if total else 0.0
    pass_rate = round(counts["passed"] * 100 / completed, 2) if completed else 0.0
    coverage = coverage or {}
    uncovered = coverage.get("uncovered_requirement_ids") or []

    if critical or counts["failed"]:
        release_status = "FAIL"
    elif counts["blocked"] or counts["skipped"] or counts["not_run"] or uncovered:
        release_status = "INCOMPLETE"
    elif high:
        release_status = "REVIEW_REQUIRED"
    elif total == 0:
        release_status = "NO_EXECUTION"
    else:
        release_status = "PASS"

    return {
        "release_status": release_status,
        "step_counts": counts,
        "total_steps": total,
        "completion_percent": completion,
        "pass_rate_completed": pass_rate,
        "open_defect_count": len(open_defects),
        "critical_defect_count": critical,
        "high_defect_count": high,
        "uncovered_requirement_ids": sorted(map(str, uncovered)),
        "requirement_coverage_percent": float(coverage.get("coverage_percent") or 0.0),
        "decision_rule": "PASS requires all steps executed without failures/skips/blocks and no uncovered requirements or open critical/high defects.",
    }

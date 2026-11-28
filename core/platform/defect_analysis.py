from __future__ import annotations
import json
from typing import Any
from core.ai_provider import get_ai_provider
from core.platform.contracts import PlatformValidationError

CATEGORIES = {
    "APPLICATION", "DATA", "ENVIRONMENT", "TEST_DESIGN",
    "LOCATOR", "TIMEOUT", "FLAKY", "UNKNOWN",
}
SCHEMA = {
    "type": "object",
    "properties": {
        "hypotheses": {"type": "array", "items": {"type": "object", "properties": {
            "category": {"type": "string"},
            "hypothesis": {"type": "string"},
            "confidence": {"type": "number"},
            "evidence_refs": {"type": "array", "items": {"type": "string"}},
            "recommended_checks": {"type": "array", "items": {"type": "string"}},
        }, "required": ["category", "hypothesis", "confidence", "evidence_refs", "recommended_checks"]}}
    },
    "required": ["hypotheses"],
}

def _safe_evidence(evidence: list[dict[str, Any]]) -> list[dict[str, str]]:
    safe = []
    for item in evidence[:20]:
        if not isinstance(item, dict):
            continue
        evidence_id = str(item.get("evidence_id") or item.get("id") or "").strip()
        if not evidence_id:
            continue
        # Do not send screenshots, request/response bodies, credentials or arbitrary blobs to the model.
        safe.append({
            "evidence_id": evidence_id[:100],
            "type": str(item.get("type") or item.get("evidence_type") or "")[:80],
            "summary": str(item.get("summary") or item.get("message") or "")[:1200],
            "status": str(item.get("status") or "")[:40],
        })
    return safe

def analyze_failure(failure: dict[str, Any],
                    evidence: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return evidence-referenced AI hypotheses; never auto-create or close a defect."""
    safe_evidence = _safe_evidence(evidence)
    if not safe_evidence:
        raise PlatformValidationError("Failure analysis requires at least one evidence reference.")
    evidence_ids = {item["evidence_id"] for item in safe_evidence}
    safe_failure = {
        "step_id": str(failure.get("step_id") or "")[:120],
        "system_id": str(failure.get("system_id") or "")[:120],
        "module_id": str(failure.get("module_id") or "")[:120],
        "action": str(failure.get("action") or "")[:80],
        "error_type": str(failure.get("error_type") or "")[:120],
        "message": str(failure.get("message") or "")[:1500],
        "expected": str(failure.get("expected") or "")[:800],
        "actual_summary": str(failure.get("actual_summary") or "")[:1200],
    }
    prompt = {
        "task": "Analyze a software test failure and produce hypotheses, not definitive root causes.",
        "failure": safe_failure,
        "evidence": safe_evidence,
        "rules": [
            "Use only facts present in the supplied failure and evidence summaries.",
            "Every hypothesis must cite one or more evidence_ids from the supplied evidence.",
            "Do not invent source code, configuration, business rules, API behavior or database records.",
            "Separate product defects from environment, test-design, locator and flaky-test hypotheses.",
            "Confidence is a calibrated estimate, not proof.",
            "Recommend safe diagnostic checks; never recommend modifying production data or bypassing security.",
            "Return at most three concise hypotheses in Vietnamese when input is Vietnamese.",
        ],
    }
    result = get_ai_provider().generate_json(
        json.dumps(prompt, ensure_ascii=False), SCHEMA, 4096
    )
    items = result.get("hypotheses", []) if isinstance(result, dict) else []
    if not isinstance(items, list) or len(items) > 3:
        raise PlatformValidationError("AI failure analysis returned an invalid hypotheses list.")
    validated = []
    for item in items:
        if not isinstance(item, dict):
            continue
        category = str(item.get("category") or "").upper()
        refs = list(dict.fromkeys(map(str, item.get("evidence_refs") or [])))
        confidence = float(item.get("confidence", 0))
        if category not in CATEGORIES:
            raise PlatformValidationError(f"Unsupported defect category: {category}.")
        if not refs or set(refs) - evidence_ids:
            raise PlatformValidationError("AI referenced evidence that was not supplied.")
        if not 0 <= confidence <= 1:
            raise PlatformValidationError("AI confidence must be between 0 and 1.")
        hypothesis = str(item.get("hypothesis") or "").strip()
        if not hypothesis:
            raise PlatformValidationError("AI returned an empty failure hypothesis.")
        validated.append({
            "category": category,
            "hypothesis": hypothesis,
            "confidence": confidence,
            "evidence_refs": refs,
            "recommended_checks": [
                str(value)[:500] for value in (item.get("recommended_checks") or [])[:5]
            ],
            "status": "AI_HYPOTHESIS_REQUIRES_REVIEW",
        })
    return validated

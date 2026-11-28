import pytest
import core.platform.defect_analysis as analyzer
from core.platform.contracts import PlatformValidationError

def test_ai_failure_hypotheses_must_reference_supplied_evidence(monkeypatch):
    class Provider:
        def generate_json(self, prompt, schema, max_tokens):
            return {"hypotheses": [{
                "category": "LOCATOR",
                "hypothesis": "Nút thao tác chưa còn đúng locator.",
                "confidence": 0.72,
                "evidence_refs": ["EV-01"],
                "recommended_checks": ["Kiểm tra lại mapping trong staging."],
            }]}
    monkeypatch.setattr(analyzer, "get_ai_provider", lambda: Provider())
    result = analyzer.analyze_failure(
        {"step_id": "submit", "error_type": "TimeoutError"},
        [{"evidence_id": "EV-01", "type": "screenshot", "summary": "Nút gửi không xuất hiện"}],
    )
    assert result[0]["evidence_refs"] == ["EV-01"]
    assert result[0]["status"] == "AI_HYPOTHESIS_REQUIRES_REVIEW"

def test_ai_failure_analysis_rejects_unknown_evidence_refs(monkeypatch):
    class Provider:
        def generate_json(self, prompt, schema, max_tokens):
            return {"hypotheses": [{
                "category": "APPLICATION", "hypothesis": "Lỗi ứng dụng",
                "confidence": 0.8, "evidence_refs": ["NOT-SUPPLIED"],
                "recommended_checks": [],
            }]}
    monkeypatch.setattr(analyzer, "get_ai_provider", lambda: Provider())
    with pytest.raises(PlatformValidationError):
        analyzer.analyze_failure(
            {"step_id": "s"}, [{"evidence_id": "EV-1", "summary": "HTTP 500"}]
        )

from core.platform.quality import summarize_quality

def test_quality_summary_does_not_pass_with_skipped_blocked_or_uncovered_items():
    result = summarize_quality(
        [
            {"status": "PASSED"},
            {"status": "SKIPPED"},
            {"status": "BLOCKED"},
        ],
        [],
        {"coverage_percent": 90, "uncovered_requirement_ids": ["R-10"]},
    )
    assert result["release_status"] == "INCOMPLETE"
    assert result["completion_percent"] == 33.33

def test_quality_summary_fails_on_failed_step_or_critical_defect():
    failed = summarize_quality([{"status": "FAILED"}], [], {"coverage_percent": 100})
    assert failed["release_status"] == "FAIL"
    defect = summarize_quality([{"status": "PASSED"}], [{"severity": "CRITICAL", "status": "OPEN"}],
                               {"coverage_percent": 100})
    assert defect["release_status"] == "FAIL"

def test_quality_summary_requires_execution_before_pass():
    assert summarize_quality([], [], {"coverage_percent": 100})["release_status"] == "NO_EXECUTION"
    assert summarize_quality([{"status": "PASSED"}], [], {"coverage_percent": 100})["release_status"] == "PASS"

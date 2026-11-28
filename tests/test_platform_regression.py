import pytest
from core.platform.regression import select_regression_cases

def test_requirement_change_selects_only_linked_cases_and_scenario_cases():
    result = select_regression_cases(
        {"type": "requirement", "entity_id": "R-01"},
        [{"req_key": "R-01"}, {"req_key": "R-02"}],
        [{"scenario_id": "S-01", "requirement_ids": ["R-01"]}],
        [
            {"case_key": "TC-01", "req_key": "R-01", "priority": "HIGH"},
            {"case_key": "TC-02", "scenario_id": "S-01"},
            {"case_key": "TC-03", "req_key": "R-02"},
        ],
    )
    assert {item["case_id"] for item in result["selected_cases"]} == {"TC-01", "TC-02"}
    assert result["selected_cases"][0]["case_id"] == "TC-01"

def test_semantic_target_change_selects_target_usage_not_whole_system():
    result = select_regression_cases(
        {"type": "semantic_target", "entity_id": "invoice.submit",
         "system_id": "erp", "page_id": "invoice.list"},
        [], [],
        [
            {"case_key": "TC-01", "system_ids": ["erp"],
             "targets": [{"system_id": "erp", "page_id": "invoice.list", "target_id": "invoice.submit"}]},
            {"case_key": "TC-02", "system_ids": ["erp"],
             "targets": [{"system_id": "erp", "page_id": "invoice.list", "target_id": "invoice.amount"}]},
        ],
    )
    assert [item["case_id"] for item in result["selected_cases"]] == ["TC-01"]

def test_regression_reports_untraceable_cases():
    result = select_regression_cases(
        {"type": "system", "entity_id": "erp"},
        [], [],
        [{"case_key": "TC-ORPHAN"}],
    )
    assert result["untraceable_case_ids"] == ["TC-ORPHAN"]

import pytest
from core.platform.contracts import PlatformValidationError
from core.platform.repository import validate_environment_url

def test_environment_url_requires_https_and_allowlisted_host():
    assert validate_environment_url(
        "https://erp.example.test/api", ["erp.example.test"]
    ) == "https://erp.example.test/api"
    with pytest.raises(PlatformValidationError):
        validate_environment_url("http://erp.example.test", ["erp.example.test"])
    with pytest.raises(PlatformValidationError):
        validate_environment_url("https://other.example.test", ["erp.example.test"])

def test_environment_url_rejects_embedded_credentials_and_local_http_is_allowed():
    with pytest.raises(PlatformValidationError):
        validate_environment_url("https://user:password@erp.example.test", ["erp.example.test"])
    assert validate_environment_url("http://127.0.0.1:8080", ["127.0.0.1"]) == "http://127.0.0.1:8080"


def test_business_requirement_key_resolves_to_latest_approved_internal_id():
    from core.platform.repository import _resolve_requirement_ids
    class Cursor:
        def __init__(self, row): self.row = row
        def fetchone(self): return self.row
    class Connection:
        def __init__(self): self.calls = []
        def execute(self, sql, params):
            self.calls.append((sql, params))
            if "requirement_id=%s" in sql:
                return Cursor(None)
            return Cursor({"requirement_id": "internal-req-v3"})
    connection = Connection()
    resolved = _resolve_requirement_ids(connection, "project-1", ["BR-REQ-01"])
    assert resolved == ["internal-req-v3"]
    assert connection.calls[1][1] == ("project-1", "BR-REQ-01")

def test_requirement_resolver_rejects_unknown_key_instead_of_cross_project_guessing():
    from core.platform.repository import _resolve_requirement_ids
    class Cursor:
        def fetchone(self): return None
    class Connection:
        def execute(self, sql, params): return Cursor()
    with pytest.raises(PlatformValidationError):
        _resolve_requirement_ids(Connection(), "project-1", ["REQ-NOT-IN-PROJECT"])

def test_workflow_profile_versions_are_pinned_and_round_trip():
    from core.platform.contracts import PlatformValidationError, WorkflowSpec
    workflow = WorkflowSpec.from_dict({
        "workflow_id": "w1", "project_id": "p1", "name": "Cross-system",
        "steps": [
            {"step_id": "read", "system_id": "erp", "module_id": "sales",
             "adapter": "ui", "action": "navigate", "inputs": {"page_id": "sales.list"}}
        ],
        "profile_versions": {"erp": "profile-version-7"},
    })
    assert workflow.to_dict()["profile_versions"] == {"erp": "profile-version-7"}
    with pytest.raises(PlatformValidationError):
        WorkflowSpec.from_dict({
            "workflow_id": "w1", "project_id": "p1", "name": "Bad binding",
            "steps": [
                {"step_id": "read", "system_id": "erp", "module_id": "sales",
                 "adapter": "ui", "action": "navigate"}
            ],
            "profile_versions": {"other-system": "profile-version-7"},
        })

def test_workflow_rejects_nested_credentials_but_allows_secret_reference():
    from core.platform.contracts import PlatformValidationError, StepSpec
    StepSpec.from_dict({
        "step_id": "s", "system_id": "erp", "module_id": "sales",
        "adapter": "api", "action": "get",
        "inputs": {"query": {"customer_id": "QA-001"}, "secret_ref": "secret://sit/erp"},
    })
    with pytest.raises(PlatformValidationError):
        StepSpec.from_dict({
            "step_id": "s", "system_id": "erp", "module_id": "sales",
            "adapter": "api", "action": "get",
            "inputs": {"headers": {"X-Api-Key": "raw-secret"}},
        })

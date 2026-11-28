import pytest
from core.platform.contracts import ExecutionStatus, PlatformValidationError, StepSpec
from core.platform.adapters.api import APIConnection, RestAPIAdapter
from core.platform.adapters.database import ReadOnlyDatabaseAdapter

def step(adapter, action, inputs=None):
    return StepSpec(
        step_id="s1", system_id="bank", module_id="ccm",
        adapter=adapter, action=action, inputs=inputs or {},
    )

def test_api_adapter_build_url_enforces_exact_allowlisted_host():
    connection = APIConnection(
        base_url="https://api.bank.example.test",
        allowed_hosts=("api.bank.example.test",),
    )
    assert RestAPIAdapter.build_url(connection, "/v1/status", {"id": "A1"}) == \
        "https://api.bank.example.test/v1/status?id=A1"
    with pytest.raises(PlatformValidationError):
        RestAPIAdapter.build_url(connection, "https://attacker.example/v1")
    with pytest.raises(PlatformValidationError):
        RestAPIAdapter.build_url(connection, "//attacker.example/v1")

def test_api_adapter_rejects_remote_http_and_unallowlisted_base_host():
    with pytest.raises(PlatformValidationError):
        RestAPIAdapter.build_url(
            APIConnection("http://api.example.test", ("api.example.test",)), "/health"
        )
    with pytest.raises(PlatformValidationError):
        RestAPIAdapter.build_url(
            APIConnection("https://api.example.test", ("other.example.test",)), "/health"
        )

def test_database_adapter_accepts_only_approved_select_queries():
    adapter = ReadOnlyDatabaseAdapter(lambda system_id: None, {
        "account_lookup": "SELECT account_id, status FROM accounts WHERE account_id = %(account_id)s"
    })
    adapter.validate_query(adapter.query_catalog["account_lookup"])
    with pytest.raises(PlatformValidationError):
        adapter.validate_query("DELETE FROM accounts")
    with pytest.raises(PlatformValidationError):
        adapter.validate_query("SELECT 1; DROP TABLE accounts")
    with pytest.raises(PlatformValidationError):
        adapter.validate_query("SELECT 1 /* update account */")

def test_write_api_execution_is_blocked_by_default():
    import asyncio
    adapter = RestAPIAdapter({
        "bank": APIConnection("https://api.bank.example.test", ("api.bank.example.test",))
    })
    result = asyncio.run(adapter.execute(step("api", "submit", {
        "method": "POST", "path": "/v1/guarantees", "body": {"amount": 100}
    }), {}))
    assert result.status == ExecutionStatus.BLOCKED
    assert "disabled" in result.message

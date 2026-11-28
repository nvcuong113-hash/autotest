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


def test_ui_adapter_uses_verified_semantic_target_registry():
    import asyncio
    from core.platform.adapters.ui import PlaywrightUIAdapter
    from core.platform.contracts import ExecutionStatus, StepSpec

    class Locator:
        def __init__(self): self.clicked = False
        async def click(self, timeout=None): self.clicked = True
    class Page:
        url = "https://erp.example.test/invoices"
        def __init__(self): self.button = Locator()
        def locator(self, selector):
            assert selector == "button[data-action='submit']"
            return self.button

    page = Page()
    profile = {
        "policies": {"require_verified_targets": True},
        "pages": {"invoice.list": {"path": "/invoices", "targets": {
            "invoice.submit": {"verified": True, "by": "css", "value": "button[data-action='submit']"}
        }}},
        "shared_targets": {},
    }
    adapter = PlaywrightUIAdapter(
        pages={"erp": page}, profiles={"erp": profile},
        base_urls={"erp": "https://erp.example.test"}, allow_state_changes=True,
    )
    step = StepSpec(
        step_id="submit", system_id="erp", module_id="invoice",
        adapter="ui", action="click", target="invoice.submit",
        inputs={"page_id": "invoice.list"},
    )
    result = asyncio.run(adapter.execute(step, {}))
    assert result.status == ExecutionStatus.PASSED
    assert page.button.clicked is True

def test_ui_adapter_blocks_unverified_or_missing_semantic_targets():
    import asyncio
    from core.platform.adapters.ui import PlaywrightUIAdapter
    from core.platform.contracts import ExecutionStatus, StepSpec

    class Page:
        url = "https://erp.example.test"
        def locator(self, selector): raise AssertionError("must not resolve unverified target")
    profile = {
        "policies": {"require_verified_targets": True},
        "pages": {"invoice.list": {"path": "/invoices", "targets": {
            "invoice.submit": {"verified": False, "by": "css", "value": "button"}
        }}},
        "shared_targets": {},
    }
    adapter = PlaywrightUIAdapter(
        pages={"erp": Page()}, profiles={"erp": profile},
        base_urls={"erp": "https://erp.example.test"}, allow_state_changes=True,
    )
    step = StepSpec(
        step_id="submit", system_id="erp", module_id="invoice",
        adapter="ui", action="click", target="invoice.submit",
        inputs={"page_id": "invoice.list"},
    )
    result = asyncio.run(adapter.execute(step, {}))
    assert result.status == ExecutionStatus.BLOCKED

def test_job_queue_rejects_non_terminal_finish_status_before_database_access():
    from core.platform.job_queue import PostgresJobQueue
    queue = PostgresJobQueue(lambda: (_ for _ in ()).throw(AssertionError("DB should not be opened")))
    with pytest.raises(ValueError):
        queue.finish("job-1", "worker-1", "QUEUED")


def test_api_adapter_checks_json_assertions_and_only_exports_selected_values(monkeypatch):
    import asyncio
    import json
    from core.platform.adapters import api as api_module
    from core.platform.adapters.api import APIConnection, RestAPIAdapter
    from core.platform.contracts import ExecutionStatus, StepSpec

    class Response:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self, limit): return json.dumps({
            "data": {"state": "READY", "access_token": "do-not-export"}
        }).encode()
    class Opener:
        def open(self, request, timeout): return Response()
    monkeypatch.setattr(api_module, "build_opener", lambda *args: Opener())
    adapter = RestAPIAdapter({
        "bank": APIConnection("https://api.bank.example.test", ("api.bank.example.test",))
    })
    step = StepSpec(
        step_id="read", system_id="bank", module_id="ccm",
        adapter="api", action="get",
        inputs={"method": "GET", "path": "/v1/status", "output_paths": ["data.state", "data.access_token"]},
        assertions=({"path": "data.state", "equals": "READY"},),
    )
    result = asyncio.run(adapter.execute(step, {}))
    assert result.status == ExecutionStatus.PASSED
    assert result.outputs["values"] == {"data.state": "READY"}
    assert "do-not-export" not in str(result.to_dict())

def test_database_adapter_exports_only_explicit_columns_and_checks_row_count():
    import asyncio
    from core.platform.adapters.database import ReadOnlyDatabaseAdapter
    from core.platform.contracts import ExecutionStatus, StepSpec

    class Cursor:
        description = [("status",), ("secret_value",)]
        def execute(self, sql, params=None): pass
        def fetchmany(self, limit): return [("READY", "private")]
    class Connection:
        def cursor(self): return Cursor()
        def close(self): pass
    adapter = ReadOnlyDatabaseAdapter(
        lambda system_id: Connection(),
        {"status_lookup": "SELECT status, secret_value FROM account_status WHERE account_id=%(id)s"},
    )
    step = StepSpec(
        step_id="db", system_id="bank", module_id="ccm",
        adapter="database", action="select",
        inputs={"query_id": "status_lookup", "params": {"id": "A1"},
                "expected_row_count": 1, "output_columns": ["status"]},
    )
    result = asyncio.run(adapter.execute(step, {}))
    assert result.status == ExecutionStatus.PASSED
    assert result.outputs["rows"] == [{"status": "READY"}]
    assert "private" not in str(result.to_dict())

def test_api_redirect_handler_does_not_follow_to_unapproved_host():
    from urllib.request import Request
    from core.platform.adapters.api import _NoRedirect
    request = Request("https://api.example.test/resource")
    assert _NoRedirect().redirect_request(
        request, None, 302, "Found", {}, "https://attacker.example/steal"
    ) is None


def test_queue_worker_marks_successful_job_passed():
    from core.platform.worker import QueueWorker
    class Queue:
        def __init__(self): self.finished = None
        def claim(self, worker_id): return {"job_id": "job-1"}
        def heartbeat(self, job_id, worker_id): return True
        def finish(self, job_id, worker_id, status, summary):
            self.finished = (job_id, worker_id, status, summary)
            return True
    queue = Queue()
    worker = QueueWorker(queue, lambda job: {"status": "PASSED", "summary": {"passed_steps": 3}}, "worker-1")
    assert worker.run_once() is True
    assert queue.finished == ("job-1", "worker-1", "PASSED", {"passed_steps": 3})

def test_queue_worker_sanitizes_handler_exception_details():
    from core.platform.worker import QueueWorker
    class Queue:
        def __init__(self): self.finished = None
        def claim(self, worker_id): return {"job_id": "job-2"}
        def heartbeat(self, job_id, worker_id): return True
        def finish(self, job_id, worker_id, status, summary):
            self.finished = (status, summary)
            return True
    queue = Queue()
    def fail(job):
        raise RuntimeError("sensitive request body must not be included in queue summary")
    assert QueueWorker(queue, fail, "worker-2").run_once() is True
    assert queue.finished[0] == "FAILED"
    assert "sensitive request body" not in str(queue.finished[1])
    assert queue.finished[1]["error_type"] == "RuntimeError"


def test_ui_state_changing_actions_are_blocked_by_default():
    import asyncio
    from core.platform.adapters.ui import PlaywrightUIAdapter
    from core.platform.contracts import ExecutionStatus, StepSpec
    class Page:
        url = "https://erp.example.test"
    adapter = PlaywrightUIAdapter(
        pages={"erp": Page()},
        profiles={"erp": {"pages": {}, "shared_targets": {}}},
        base_urls={"erp": "https://erp.example.test"},
    )
    step = StepSpec(
        step_id="submit", system_id="erp", module_id="sales",
        adapter="ui", action="click", target="invoice.submit",
    )
    result = asyncio.run(adapter.execute(step, {}))
    assert result.status == ExecutionStatus.BLOCKED
    assert "disabled" in result.message

def test_api_adapter_blocks_auth_and_host_header_overrides():
    import asyncio
    from core.platform.adapters.api import APIConnection, RestAPIAdapter
    from core.platform.contracts import ExecutionStatus, StepSpec
    adapter = RestAPIAdapter({
        "bank": APIConnection("https://api.bank.example.test", ("api.bank.example.test",))
    })
    step = StepSpec(
        step_id="read", system_id="bank", module_id="ccm",
        adapter="api", action="get",
        inputs={"method": "GET", "path": "/v1/status", "headers": {"Host": "attacker.example"}},
    )
    result = asyncio.run(adapter.execute(step, {}))
    assert result.status == ExecutionStatus.BLOCKED
    assert "override" in result.message


def test_workflow_job_handler_connects_postgres_job_to_engine_and_records_events():
    import asyncio
    import json
    from core.platform.contracts import ExecutionStatus, StepResult
    from core.platform.worker import WorkflowJobHandler
    class Queue:
        def __init__(self): self.events = []; self.steps = []
        def record_event(self, job_id, event_type, detail):
            self.events.append((job_id, event_type, detail))
        def start_step_execution(self, job_id, project_id, event):
            self.steps.append(("START", job_id, project_id, event["step_id"]))
        def finish_step_execution(self, job_id, project_id, event):
            self.steps.append((event["status"], job_id, project_id, event["step_id"]))
    class Adapter:
        async def execute(self, step, context):
            return StepResult(step.step_id, ExecutionStatus.PASSED, outputs={"result": "OK"})
    queue = Queue()
    handler = WorkflowJobHandler(
        queue,
        topology_loader=lambda job: {
            "systems": [{"system_id": "bank", "modules": [{"module_id": "ccm"}]}],
            "environments": [{"environment_id": "sit", "systems": {
                "bank": {"base_url": "https://bank.example.test"}
            }}],
        },
        adapter_factory=lambda job, topology: {"api": Adapter()},
    )
    job = {
        "job_id": "job-e2e",
        "project_id": "p1",
        "payload": {
            "workflow": {
                "workflow_id": "w1", "project_id": "p1", "name": "CCM smoke",
                "steps": [{"step_id": "read", "system_id": "bank", "module_id": "ccm",
                           "adapter": "api", "action": "get"}],
            },
            "context": {"data": {"case_ref": "QA-001"}},
        },
    }
    result = asyncio.run(handler(job))
    assert result["status"] == "PASSED"
    assert result["summary"]["step_status_counts"]["passed"] == 1
    assert any(event[1] == "WORKFLOW_FINISHED" for event in queue.events)
    assert ("START", "job-e2e", "p1", "read") in queue.steps
    assert ("PASSED", "job-e2e", "p1", "read") in queue.steps


def test_workflow_job_handler_closes_async_adapter_runtime():
    import asyncio
    from core.platform.contracts import ExecutionStatus, StepResult
    from core.platform.worker import AdapterRuntime, WorkflowJobHandler

    class Queue:
        def record_event(self, job_id, event_type, detail): pass
        def start_step_execution(self, job_id, project_id, event): pass
        def finish_step_execution(self, job_id, project_id, event): pass
    class Adapter:
        async def execute(self, step, context):
            return StepResult(step.step_id, ExecutionStatus.PASSED)
    closed = {"value": False}
    async def close():
        closed["value"] = True
    async def factory(job, topology):
        await asyncio.sleep(0)
        return AdapterRuntime({"api": Adapter()}, close=close)
    handler = WorkflowJobHandler(
        Queue(),
        topology_loader=lambda job: {
            "systems": [{"system_id": "erp", "modules": [{"module_id": "sales"}]}],
            "environments": [{"environment_id": "sit", "systems": {
                "erp": {"base_url": "https://erp.example.test"}
            }}],
        },
        adapter_factory=factory,
    )
    result = asyncio.run(handler({
        "job_id": "job-runtime",
        "project_id": "p-runtime",
        "payload": {"workflow": {
            "workflow_id": "w", "project_id": "p", "name": "Lifecycle",
            "steps": [{"step_id": "s", "system_id": "erp", "module_id": "sales",
                       "adapter": "api", "action": "get"}],
        }},
    }))
    assert result["status"] == "PASSED"
    assert closed["value"] is True


def test_reconciliation_adapter_compares_cross_system_values_and_tolerances():
    import asyncio
    from core.platform.adapters.reconciliation import ReconciliationAdapter
    from core.platform.contracts import ExecutionStatus, StepSpec
    adapter = ReconciliationAdapter()
    step = StepSpec(
        step_id="reconcile", system_id="bank", module_id="ccm",
        adapter="assertion", action="reconcile",
        inputs={"comparisons": [
            {"name": "reference", "left": "BG-001", "right": "BG-001", "operation": "equals"},
            {"name": "amount", "left": "100.00", "right": "100.01",
             "operation": "numeric_tolerance", "tolerance": "0.02"},
        ]},
    )
    result = asyncio.run(adapter.execute(step, {}))
    assert result.status == ExecutionStatus.PASSED
    assert result.outputs["passed_count"] == 2

def test_reconciliation_adapter_fails_on_cross_system_mismatch_and_requires_tolerance():
    import asyncio
    from core.platform.adapters.reconciliation import ReconciliationAdapter
    from core.platform.contracts import ExecutionStatus, StepSpec
    adapter = ReconciliationAdapter()
    step = StepSpec(
        step_id="reconcile", system_id="bank", module_id="ccm",
        adapter="assertion", action="reconcile",
        inputs={"comparisons": [
            {"name": "status", "left": "PENDING", "right": "APPROVED", "operation": "equals"}
        ]},
    )
    assert asyncio.run(adapter.execute(step, {})).status == ExecutionStatus.FAILED
    missing_tolerance = StepSpec(
        step_id="reconcile", system_id="bank", module_id="ccm",
        adapter="assertion", action="reconcile",
        inputs={"left": "1", "right": "1.001", "operation": "numeric_tolerance"},
    )
    assert asyncio.run(adapter.execute(missing_tolerance, {})).status == ExecutionStatus.BLOCKED

def test_message_adapter_uses_registered_reader_and_validates_event():
    import asyncio
    from core.platform.adapters.message import MessageEventAdapter
    from core.platform.contracts import ExecutionStatus, StepSpec
    adapter = MessageEventAdapter({
        "guarantee.events": lambda criteria: {
            "type": "GuaranteeIssued",
            "data": {"reference": criteria["correlation_id"], "status": "ISSUED"},
        }
    })
    step = StepSpec(
        step_id="event", system_id="bank", module_id="ccm",
        adapter="message", action="consume",
        inputs={"channel": "guarantee.events", "criteria": {"correlation_id": "BG-001"}},
        assertions=({"path": "data.status", "equals": "ISSUED"},),
    )
    result = asyncio.run(adapter.execute(step, {}))
    assert result.status == ExecutionStatus.PASSED
    assert result.outputs["correlation_id_present"] is True


def test_job_queue_requires_workflow_id_and_version_as_a_pair():
    import pytest
    from core.platform.job_queue import PostgresJobQueue
    queue = PostgresJobQueue(lambda: (_ for _ in ()).throw(AssertionError("DB must not be opened")))
    with pytest.raises(ValueError):
        queue.enqueue(
            job_id="job-1", project_id="p1", environment_id="sit",
            payload={}, workflow_id="wf-1", workflow_version=None,
        )
    with pytest.raises(ValueError):
        queue.enqueue(
            job_id="job-2", project_id="p1", environment_id="sit",
            payload={}, workflow_id=None, workflow_version=2,
        )
    with pytest.raises(ValueError):
        queue.enqueue(
            job_id="job-3", project_id="p1", environment_id="sit",
            payload={}, workflow_id="wf-1", workflow_version=0,
        )

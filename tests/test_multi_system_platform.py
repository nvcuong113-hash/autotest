import asyncio
import pytest
from core.platform.contracts import ExecutionStatus, PlatformValidationError, StepResult, WorkflowSpec
from core.platform.registry import validate_topology
from core.platform.workflow_engine import WorkflowEngine, validate_workflow
from core.platform.coverage import build_requirement_coverage

def sample_topology():
    return {
        "systems": [
            {"system_id": "erp", "modules": [{"module_id": "sales"}]},
            {"system_id": "bank", "modules": [{"module_id": "ccm"}]},
        ],
        "environments": [{
            "environment_id": "sit", "systems": {
                "erp": {"base_url": "https://erp.example.test", "allowed_hosts": ["erp.example.test"]},
                "bank": {"base_url": "https://bank.example.test", "allowed_hosts": ["bank.example.test"], "secret_ref": "secret://sit/bank"},
            }
        }]
    }

def sample_workflow():
    data_ref = "$" + "{steps.create.outputs.reference}"
    return WorkflowSpec.from_dict({
        "workflow_id": "e2e-1", "project_id": "p1", "name": "ERP to bank",
        "max_concurrency": 2,
        "steps": [
            {"step_id": "create", "system_id": "erp", "module_id": "sales", "adapter": "api", "action": "create"},
            {"step_id": "submit", "system_id": "bank", "module_id": "ccm", "adapter": "api", "action": "submit",
             "depends_on": ["create"], "inputs": {"reference": data_ref}},
            {"step_id": "reconcile", "system_id": "bank", "module_id": "ccm", "adapter": "assertion", "action": "compare",
             "depends_on": ["submit"]},
        ]
    })

def test_topology_supports_multiple_systems_modules_and_environments():
    result = validate_topology(sample_topology())
    assert result["system_count"] == 2
    assert result["module_count"] == 2
    assert result["environment_count"] == 1

def test_topology_rejects_remote_http_and_plaintext_credentials():
    data = sample_topology()
    data["environments"][0]["systems"]["erp"]["base_url"] = "http://erp.example.test"
    with pytest.raises(PlatformValidationError):
        validate_topology(data)
    data = sample_topology()
    data["environments"][0]["systems"]["erp"]["password"] = "not-allowed"
    with pytest.raises(PlatformValidationError):
        validate_topology(data)

def test_workflow_builds_cross_system_dependency_layers():
    plan = sample_workflow()
    layers = validate_workflow(plan, {"erp", "bank"}, {"erp": {"sales"}, "bank": {"ccm"}})
    assert layers == [["create"], ["submit"], ["reconcile"]]

def test_workflow_rejects_cycles_and_retry_for_non_idempotent_steps():
    raw = sample_workflow().to_dict()
    raw["steps"][0]["depends_on"] = ["reconcile"]
    with pytest.raises(PlatformValidationError):
        validate_workflow(WorkflowSpec.from_dict(raw))
    raw = sample_workflow().to_dict()
    raw["steps"][0]["max_retries"] = 1
    with pytest.raises(PlatformValidationError):
        validate_workflow(WorkflowSpec.from_dict(raw))

def test_workflow_passes_outputs_between_systems():
    class Adapter:
        async def execute(self, step, context):
            if step.step_id == "create":
                return StepResult(step.step_id, ExecutionStatus.PASSED, outputs={"reference": "BG-001"})
            if step.step_id == "submit":
                assert step.inputs["reference"] == "BG-001"
            return StepResult(step.step_id, ExecutionStatus.PASSED)
    result = asyncio.run(WorkflowEngine({"api": Adapter(), "assertion": Adapter()}).run(sample_workflow()))
    assert result.status == ExecutionStatus.PASSED
    assert result.step_results["reconcile"].status == ExecutionStatus.PASSED

def test_failed_dependency_skips_downstream_steps():
    class Adapter:
        async def execute(self, step, context):
            return StepResult(step.step_id, ExecutionStatus.FAILED, message="business assertion failed")
    result = asyncio.run(WorkflowEngine({"api": Adapter(), "assertion": Adapter()}).run(sample_workflow()))
    assert result.step_results["submit"].status == ExecutionStatus.SKIPPED
    assert result.step_results["reconcile"].status == ExecutionStatus.SKIPPED

def test_non_idempotent_action_is_never_retried():
    class Adapter:
        def __init__(self): self.calls = 0
        async def execute(self, step, context):
            self.calls += 1
            return StepResult(step.step_id, ExecutionStatus.FAILED, retryable=True)
    adapter = Adapter()
    plan = WorkflowSpec.from_dict({
        "workflow_id": "w", "project_id": "p", "name": "No retry",
        "steps": [{"step_id": "submit", "system_id": "erp", "module_id": "sales",
                   "adapter": "api", "action": "submit", "max_retries": 0}]
    })
    result = asyncio.run(WorkflowEngine({"api": adapter}).run(plan))
    assert adapter.calls == 1
    assert result.status == ExecutionStatus.FAILED

def test_idempotent_retry_occurs_only_when_adapter_marks_failure_retryable():
    class Adapter:
        def __init__(self): self.calls = 0
        async def execute(self, step, context):
            self.calls += 1
            if self.calls == 1:
                return StepResult(step.step_id, ExecutionStatus.FAILED, retryable=True)
            return StepResult(step.step_id, ExecutionStatus.PASSED)
    adapter = Adapter()
    plan = WorkflowSpec.from_dict({
        "workflow_id": "w", "project_id": "p", "name": "Retry safe read",
        "steps": [{"step_id": "read", "system_id": "erp", "module_id": "sales",
                   "adapter": "api", "action": "get", "idempotent": True, "max_retries": 1}]
    })
    result = asyncio.run(WorkflowEngine({"api": adapter}).run(plan))
    assert adapter.calls == 2
    assert result.status == ExecutionStatus.PASSED
    assert result.step_results["read"].attempts == 2

def test_workflow_can_run_diagnostic_step_after_failure():
    class Adapter:
        async def execute(self, step, context):
            status = ExecutionStatus.FAILED if step.step_id == "main" else ExecutionStatus.PASSED
            return StepResult(step.step_id, status)
    plan = WorkflowSpec.from_dict({
        "workflow_id": "w", "project_id": "p", "name": "Diagnostics",
        "steps": [
            {"step_id": "main", "system_id": "erp", "module_id": "sales", "adapter": "api", "action": "submit"},
            {"step_id": "diagnose", "system_id": "erp", "module_id": "sales", "adapter": "assertion",
             "action": "collect", "depends_on": ["main"], "run_if": "any_failed"},
        ]
    })
    result = asyncio.run(WorkflowEngine({"api": Adapter(), "assertion": Adapter()}).run(plan))
    assert result.step_results["diagnose"].status == ExecutionStatus.PASSED
    assert result.status == ExecutionStatus.FAILED

def test_requirement_coverage_reports_uncovered_requirements_and_orphan_cases():
    result = build_requirement_coverage(
        [{"req_key": "R1"}, {"req_key": "R2"}],
        [{"scenario_id": "S1", "requirement_ids": ["R1"]}],
        [{"case_key": "TC1", "req_key": "R1"}, {"case_key": "TC-ORPHAN"}],
    )
    assert result["coverage_percent"] == 50
    assert result["uncovered_requirement_ids"] == ["R2"]
    assert result["orphan_test_case_ids"] == ["TC-ORPHAN"]


def test_synthetic_test_data_is_deterministic_and_uses_reserved_email_domain():
    from core.platform.test_data import generate_test_data
    fields = [
        {"name": "customer_ref", "type": "uuid", "required": True},
        {"name": "contact_email", "type": "email", "required": True},
        {"name": "amount", "type": "decimal", "min": "100.00", "max": "500.00", "scale": 2},
        {"name": "same_ref", "type": "reference", "from_field": "customer_ref"},
    ]
    first = generate_test_data(fields, "suite-run-001")
    second = generate_test_data(fields, "suite-run-001")
    assert first == second
    assert first["contact_email"].endswith("@example.test")
    assert first["same_ref"] == first["customer_ref"]

def test_synthetic_test_data_rejects_circular_dependencies():
    from core.platform.test_data import generate_test_data
    with pytest.raises(PlatformValidationError):
        generate_test_data([
            {"name": "a", "type": "reference", "from_field": "b"},
            {"name": "b", "type": "reference", "from_field": "a"},
        ], "seed")

def test_workflow_resolves_data_dictionary_and_step_outputs():
    class Adapter:
        async def execute(self, step, context):
            if step.step_id == "first":
                assert step.inputs["customer"] == "CUST-001"
                return StepResult(step.step_id, ExecutionStatus.PASSED, outputs={"reference": "BG-001"})
            assert step.inputs["reference"] == "BG-001"
            return StepResult(step.step_id, ExecutionStatus.PASSED)
    plan = WorkflowSpec.from_dict({
        "workflow_id": "data-handoff", "project_id": "p", "name": "Data handoff",
        "steps": [
            {"step_id": "first", "system_id": "erp", "module_id": "sales", "adapter": "api",
             "action": "create", "inputs": {"customer": "$" + "{data.customer_id}"}},
            {"step_id": "second", "system_id": "bank", "module_id": "ccm", "adapter": "api",
             "action": "submit", "depends_on": ["first"],
             "inputs": {"reference": "$" + "{steps.first.outputs.reference}"}},
        ],
    })
    result = asyncio.run(WorkflowEngine({"api": Adapter()}).run(plan, initial_context={"data": {"customer_id": "CUST-001"}}))
    assert result.status == ExecutionStatus.PASSED

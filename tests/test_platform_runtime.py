import pytest

def test_assertion_adapter_checks_explicit_equality_and_numeric_tolerance():
    import asyncio
    from core.platform.adapters.basic import AssertionAdapter, WaitAdapter
    from core.platform.contracts import ExecutionStatus, StepSpec
    adapter=AssertionAdapter()
    equal=StepSpec(
        step_id="assert",system_id="erp",module_id="sales",
        adapter="assertion",action="assert",
        inputs={"left":"APPROVED","right":"APPROVED","operation":"equals"},
    )
    result=asyncio.run(adapter.execute(equal,{}))
    assert result.status==ExecutionStatus.PASSED
    tolerance=StepSpec(
        step_id="amount",system_id="bank",module_id="guarantee",
        adapter="assertion",action="reconcile",
        inputs={"left":"100.01","right":"100.00","operation":"numeric_tolerance","tolerance":"0.02"},
    )
    assert asyncio.run(adapter.execute(tolerance,{})).status==ExecutionStatus.PASSED
    wait=StepSpec(
        step_id="wait",system_id="erp",module_id="sales",
        adapter="wait",action="sleep",inputs={"milliseconds":0},
    )
    assert asyncio.run(WaitAdapter().execute(wait,{})).outputs["waited_ms"]==0

def test_platform_runtime_loads_project_scoped_job_topology(monkeypatch):
    import json
    import core.platform.runtime as runtime
    class Cursor:
        def __init__(self, rows): self.rows=rows
        def fetchone(self): return self.rows[0] if self.rows else None
        def fetchall(self): return self.rows
    class Connection:
        def __enter__(self): return self
        def __exit__(self,*args): return False
        def execute(self,sql,params=()):
            if "FROM platform_environments" in sql:
                return Cursor([{"environment_type":"SIT","status":"ACTIVE"}])
            if "FROM platform_systems s" in sql:
                return Cursor([{
                    "system_id":"erp","name":"ERP","system_type":"WEB",
                    "module_id":"sales","module_name":"Sales","module_description":"",
                }])
            raise AssertionError("Unexpected query")
    monkeypatch.setattr(runtime,"connect",lambda:Connection())
    workflow={
        "workflow_id":"wf-1","project_id":"p-1","name":"read only",
        "steps":[{
            "step_id":"s1","system_id":"erp","module_id":"sales",
            "adapter":"assertion","action":"assert",
            "inputs":{"left":"OK","right":"OK"},"depends_on":[],
        }],
    }
    job={
        "project_id":"p-1","environment_id":"sit",
        "payload":json.dumps({
            "workflow":workflow,
            "environment_snapshot":{
                "erp":{"base_url":"https://erp.sit.example.test",
                       "allowed_hosts":["erp.sit.example.test"],
                       "secret_ref":"","settings":{}}
            },
        }),
    }
    topology=runtime.load_job_topology(job)
    assert topology["environment_type"]=="SIT"
    assert topology["systems"][0]["system_id"]=="erp"
    assert topology["systems"][0]["modules"][0]["module_id"]=="sales"

def test_platform_secret_resolver_reads_only_registered_render_environment_key(monkeypatch):
    import core.platform.runtime as runtime
    class Cursor:
        def fetchone(self):
            return {"provider":"render_env","external_key":"ERP_READONLY_TOKEN"}
    class Connection:
        def __enter__(self): return self
        def __exit__(self,*args): return False
        def execute(self,sql,params):
            assert params==("p-1","secret://sit/erp")
            return Cursor()
    monkeypatch.setattr(runtime,"connect",lambda:Connection())
    monkeypatch.setenv("ERP_READONLY_TOKEN","synthetic-test-secret")
    assert runtime._secret_resolver("p-1")("secret://sit/erp")=="synthetic-test-secret"

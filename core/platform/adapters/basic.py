from __future__ import annotations
import asyncio
from typing import Any
from core.platform.contracts import ExecutionStatus, StepResult, StepSpec
from core.platform.adapters.reconciliation import ReconciliationAdapter

class AssertionAdapter:
    def __init__(self):
        self.reconciliation = ReconciliationAdapter()

    async def execute(self, step: StepSpec, context: dict[str, Any]) -> StepResult:
        if step.action.lower() in {"reconcile", "compare"} or step.inputs.get("comparisons"):
            return await self.reconciliation.execute(step, context)
        if "left" not in step.inputs or "right" not in step.inputs:
            return StepResult(step.step_id, ExecutionStatus.BLOCKED,
                              message="Assertion requires explicit left and right values.")
        proxy = StepSpec(
            step_id=step.step_id, system_id=step.system_id, module_id=step.module_id,
            adapter="assertion", action="reconcile",
            inputs={"left":step.inputs["left"],"right":step.inputs["right"],
                    "operation":step.inputs.get("operation","equals"),
                    "tolerance":step.inputs.get("tolerance")},
        )
        return await self.reconciliation.execute(proxy, context)

class WaitAdapter:
    async def execute(self, step: StepSpec, context: dict[str, Any]) -> StepResult:
        milliseconds=max(0,min(int(step.inputs.get("milliseconds",500)),30000))
        await asyncio.sleep(milliseconds/1000)
        return StepResult(step.step_id,ExecutionStatus.PASSED,
                          outputs={"waited_ms":milliseconds})

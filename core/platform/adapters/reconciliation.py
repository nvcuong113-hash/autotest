from __future__ import annotations
from decimal import Decimal, InvalidOperation
from typing import Any
from core.platform.contracts import ExecutionStatus, StepResult, StepSpec

def _resolve_path(value: Any, path: str) -> Any:
    current = value
    for part in str(path).split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        elif isinstance(current, list) and part.isdigit() and int(part) < len(current):
            current = current[int(part)]
        else:
            raise KeyError(path)
    return current

def _normalize(value: Any, rule: dict[str, Any]) -> Any:
    if isinstance(value, str):
        if rule.get("trim", True):
            value = value.strip()
        if rule.get("case_insensitive", False):
            value = value.casefold()
    return value

class ReconciliationAdapter:
    """Compare explicit outputs from two or more systems at E2E boundaries.

    Inputs support left/right values or step-output references resolved by the
    WorkflowEngine. The adapter never queries systems itself and never guesses
    financial tolerances; tolerances must be explicit in the approved workflow.
    """
    async def execute(self, step: StepSpec, context: dict[str, Any]) -> StepResult:
        inputs = step.inputs
        operation = str(inputs.get("operation") or "equals").lower()
        comparisons = inputs.get("comparisons")
        if comparisons is None:
            comparisons = [{
                "name": str(inputs.get("name") or "value"),
                "left": inputs.get("left"),
                "right": inputs.get("right"),
                "operation": operation,
                "tolerance": inputs.get("tolerance"),
                "left_path": inputs.get("left_path"),
                "right_path": inputs.get("right_path"),
            }]
        if not isinstance(comparisons, list) or not comparisons:
            return StepResult(step.step_id, ExecutionStatus.BLOCKED, message="At least one explicit comparison is required.")
        outcomes = []
        failures = []
        for index, comparison in enumerate(comparisons, start=1):
            if not isinstance(comparison, dict) or "left" not in comparison or "right" not in comparison:
                return StepResult(step.step_id, ExecutionStatus.BLOCKED, message=f"Comparison {index} needs left and right values.")
            try:
                left = _resolve_path(comparison["left"], str(comparison.get("left_path") or "")) if comparison.get("left_path") else comparison["left"]
                right = _resolve_path(comparison["right"], str(comparison.get("right_path") or "")) if comparison.get("right_path") else comparison["right"]
            except (KeyError, TypeError):
                return StepResult(step.step_id, ExecutionStatus.BLOCKED, message=f"Comparison {index} references a missing field.")
            rule = str(comparison.get("operation") or operation).lower()
            left = _normalize(left, comparison)
            right = _normalize(right, comparison)
            passed = False
            if rule == "equals":
                passed = left == right
            elif rule == "not_equals":
                passed = left != right
            elif rule == "contains":
                passed = str(right) in str(left)
            elif rule == "subset":
                passed = isinstance(left, (list, set, tuple)) and set(left).issubset(set(right))
            elif rule == "numeric_tolerance":
                tolerance = comparison.get("tolerance")
                if tolerance is None:
                    return StepResult(step.step_id, ExecutionStatus.BLOCKED, message="numeric_tolerance requires an explicit tolerance.")
                try:
                    passed = abs(Decimal(str(left)) - Decimal(str(right))) <= Decimal(str(tolerance))
                except (InvalidOperation, TypeError, ValueError):
                    passed = False
            else:
                return StepResult(step.step_id, ExecutionStatus.BLOCKED, message=f"Unsupported reconciliation operation: {rule}.")
            outcomes.append({"name": str(comparison.get("name") or f"comparison_{index}"), "passed": passed, "operation": rule})
            if not passed:
                failures.append(str(comparison.get("name") or f"comparison_{index}"))
        return StepResult(
            step.step_id,
            ExecutionStatus.PASSED if not failures else ExecutionStatus.FAILED,
            outputs={"comparisons": outcomes, "passed_count": len(outcomes) - len(failures), "failed_count": len(failures)},
            message="" if not failures else "Cross-system data mismatch: " + ", ".join(failures),
        )

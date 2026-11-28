from __future__ import annotations
import asyncio
import inspect
import time
from datetime import datetime, timezone
from typing import Any, Callable, Protocol
from core.platform.contracts import ExecutionStatus, PlatformValidationError, StepResult, StepSpec, WorkflowResult, WorkflowSpec

class StepAdapter(Protocol):
    async def execute(self, step: StepSpec, context: dict[str, Any]) -> StepResult: ...

class WorkflowObserver(Protocol):
    def on_event(self, event: dict[str, Any]) -> None: ...

def validate_workflow(workflow: WorkflowSpec, known_systems: set[str] | None = None,
                      known_modules: dict[str, set[str]] | None = None) -> list[list[str]]:
    """Validate system/module references and return deterministic DAG execution layers."""
    if not all((workflow.workflow_id, workflow.project_id, workflow.name)):
        raise PlatformValidationError("Workflow needs workflow_id, project_id and name.")
    ids = [step.step_id for step in workflow.steps]
    if len(ids) != len(set(ids)):
        raise PlatformValidationError("Duplicate step_id.")
    by_id = {step.step_id: step for step in workflow.steps}
    systems = {step.system_id for step in workflow.steps}
    if known_systems is not None and systems - known_systems:
        raise PlatformValidationError(f"Unknown systems: {sorted(systems - known_systems)}.")
    for step in workflow.steps:
        if known_modules is not None and step.module_id not in known_modules.get(step.system_id, set()):
            raise PlatformValidationError(f"Invalid module {step.module_id} for {step.system_id}.")
        if len(set(step.depends_on)) != len(step.depends_on):
            raise PlatformValidationError(f"Duplicate dependency in {step.step_id}.")
        missing = set(step.depends_on) - set(by_id)
        if missing or step.step_id in step.depends_on:
            raise PlatformValidationError(f"Invalid dependency in {step.step_id}: {sorted(missing)}.")
        if step.max_retries and not step.idempotent:
            raise PlatformValidationError(f"{step.step_id}: retries require idempotent=true.")
    remaining, completed, layers = set(ids), set(), []
    while remaining:
        ready = sorted(sid for sid in remaining if set(by_id[sid].depends_on) <= completed)
        if not ready:
            raise PlatformValidationError("Workflow dependency cycle detected.")
        layers.append(ready)
        completed.update(ready)
        remaining.difference_update(ready)
    return layers

def _resolve(value: Any, context: dict[str, Any]) -> Any:
    """Resolve explicit step-output references only; never evaluate expressions."""
    if isinstance(value, dict):
        return {key: _resolve(child, context) for key, child in value.items()}
    if isinstance(value, list):
        return [_resolve(child, context) for child in value]
    if not isinstance(value, str):
        return value
    if value.startswith("$" + "{data.") and value.endswith("}"):
        parts = value[2:-1].split(".")
        if len(parts) != 2 or parts[0] != "data":
            raise PlatformValidationError(f"Invalid test-data reference: {value}.")
        data = context.get("data", {})
        if parts[1] not in data:
            raise PlatformValidationError(f"Missing test-data field: {value}.")
        return data[parts[1]]
    if value.startswith("$" + "{steps.") and value.endswith("}"):
        parts = value[2:-1].split(".")
        if len(parts) != 4 or parts[0] != "steps" or parts[2] != "outputs":
            raise PlatformValidationError(f"Invalid data reference: {value}.")
        outputs = context.get("steps", {}).get(parts[1], {}).get("outputs", {})
        if parts[3] not in outputs:
            raise PlatformValidationError(f"Missing step output: {value}.")
        return outputs[parts[3]]
    return value

class WorkflowEngine:
    """DAG orchestration with bounded concurrency and idempotent-only retries.

    Adapters own UI/API/DB behavior. This engine does not invent selectors,
    execute arbitrary code, or retry non-idempotent business actions.
    """
    def __init__(self, adapters: dict[str, StepAdapter],
                 observer: WorkflowObserver | Callable[[dict[str, Any]], None] | None = None):
        self.adapters, self.observer = adapters, observer

    def _emit(self, event: dict[str, Any]) -> None:
        if self.observer:
            callback = getattr(self.observer, "on_event", self.observer)
            callback(event)

    def _emit_step_result(self, step: StepSpec, result: StepResult) -> None:
        self._emit({
            "event": "step_finished",
            "step_id": step.step_id,
            "system_id": step.system_id,
            "module_id": step.module_id,
            "status": result.status.value,
            "attempt": result.attempts,
            "duration_ms": result.duration_ms,
            "message": result.message[:500],
            "output_keys": sorted(map(str, result.outputs.keys())),
            "evidence": result.evidence[:10],
        })

    async def _one(self, step: StepSpec, context: dict[str, Any], semaphore: asyncio.Semaphore) -> StepResult:
        adapter = self.adapters.get(step.adapter)
        if adapter is None:
            result = StepResult(step.step_id, ExecutionStatus.BLOCKED, message=f"No adapter registered for {step.adapter}.")
            self._emit_step_result(step, result)
            return result
        try:
            inputs = _resolve(step.inputs, context)
        except PlatformValidationError as exc:
            result = StepResult(step.step_id, ExecutionStatus.BLOCKED, message=str(exc))
            self._emit_step_result(step, result)
            return result
        step = StepSpec(**{**step.__dict__, "inputs": inputs})
        started, attempts = time.monotonic(), 0
        async with semaphore:
            while True:
                attempts += 1
                self._emit({
                    "event": "step_started", "step_id": step.step_id,
                    "system_id": step.system_id, "module_id": step.module_id,
                    "attempt": attempts,
                })
                try:
                    operation = adapter.execute(step, context)
                    result = await asyncio.wait_for(operation, step.timeout_seconds) if inspect.isawaitable(operation) else operation
                    if not isinstance(result, StepResult):
                        raise TypeError("Adapter must return StepResult.")
                    result.step_id, result.attempts = step.step_id, attempts
                    result.duration_ms = int((time.monotonic() - started) * 1000)
                    self._emit_step_result(step, result)
                    if result.status == ExecutionStatus.FAILED and result.retryable and step.idempotent and attempts <= step.max_retries:
                        continue
                    return result
                except asyncio.TimeoutError:
                    result = StepResult(step.step_id, ExecutionStatus.FAILED, message="Step timeout.", retryable=True, attempts=attempts)
                    self._emit_step_result(step, result)
                    if step.idempotent and attempts <= step.max_retries:
                        continue
                    return result
                except Exception as exc:
                    result = StepResult(step.step_id, ExecutionStatus.FAILED, message=f"Adapter error: {type(exc).__name__}.", attempts=attempts)
                    self._emit_step_result(step, result)
                    return result

    async def run(self, workflow: WorkflowSpec, initial_context: dict[str, Any] | None = None,
                  known_systems: set[str] | None = None,
                  known_modules: dict[str, set[str]] | None = None) -> WorkflowResult:
        layers = validate_workflow(workflow, known_systems, known_modules)
        started = datetime.now(timezone.utc).isoformat()
        by_id, results = {step.step_id: step for step in workflow.steps}, {}
        context = dict(initial_context or {})
        context.setdefault("steps", {})
        semaphore, failed_seen = asyncio.Semaphore(workflow.max_concurrency), False
        for layer in layers:
            runnable = []
            for sid in layer:
                step = by_id[sid]
                dependency_statuses = [results[key].status for key in step.depends_on]
                if step.run_if == "any_failed":
                    should_run = any(status in {ExecutionStatus.FAILED, ExecutionStatus.BLOCKED} for status in dependency_statuses)
                elif step.run_if == "always":
                    should_run = True
                else:
                    should_run = all(status == ExecutionStatus.PASSED for status in dependency_statuses)
                if workflow.fail_fast and failed_seen and step.run_if != "always":
                    should_run = False
                if should_run:
                    runnable.append(step)
                else:
                    results[sid] = StepResult(sid, ExecutionStatus.SKIPPED, message="Dependency or run condition not satisfied.")
                    self._emit({
                        "event": "step_skipped", "step_id": sid,
                        "system_id": step.system_id, "module_id": step.module_id,
                        "status": ExecutionStatus.SKIPPED.value, "message": "Dependency or run condition not satisfied.",
                    })
            # Nodes in one topological layer have no dependency edges between them.
            batch_results = await asyncio.gather(*(self._one(step, context, semaphore) for step in runnable))
            for result in batch_results:
                results[result.step_id] = result
                context["steps"][result.step_id] = {"status": result.status.value, "outputs": result.outputs}
                failed_seen |= result.status in {ExecutionStatus.FAILED, ExecutionStatus.BLOCKED}
        if any(item.status == ExecutionStatus.FAILED for item in results.values()):
            status = ExecutionStatus.FAILED
        elif any(item.status == ExecutionStatus.BLOCKED for item in results.values()):
            status = ExecutionStatus.BLOCKED
        elif any(item.status == ExecutionStatus.SKIPPED for item in results.values()):
            status = ExecutionStatus.SKIPPED
        else:
            status = ExecutionStatus.PASSED
        finished = datetime.now(timezone.utc).isoformat()
        self._emit({"event": "workflow_finished", "workflow_id": workflow.workflow_id, "status": status.value})
        return WorkflowResult(workflow.workflow_id, status, results, started, finished)

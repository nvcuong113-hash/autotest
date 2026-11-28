from __future__ import annotations
from typing import Any, Callable
from core.platform.contracts import ExecutionStatus, StepResult, StepSpec

class MessageEventAdapter:
    """Validate an event/message using a configured non-production reader.

    The connector is injected by infrastructure configuration (Kafka, RabbitMQ,
    event API, etc.). Workflow data chooses only a registered channel/query key;
    it cannot supply broker credentials or arbitrary connection strings.
    """
    def __init__(self, readers: dict[str, Callable[[dict[str, Any]], Any]]):
        self.readers = readers

    async def execute(self, step: StepSpec, context: dict[str, Any]) -> StepResult:
        channel = str(step.inputs.get("channel") or "")
        reader = self.readers.get(channel)
        if reader is None:
            return StepResult(step.step_id, ExecutionStatus.BLOCKED, message="Message channel is not registered.")
        criteria = step.inputs.get("criteria") or {}
        if not isinstance(criteria, dict):
            return StepResult(step.step_id, ExecutionStatus.BLOCKED, message="Message criteria must be an object.")
        try:
            event = reader(criteria)
            if hasattr(event, "__await__"):
                event = await event
        except Exception as exc:
            return StepResult(step.step_id, ExecutionStatus.FAILED,
                              message=f"Message reader error: {type(exc).__name__}.",
                              retryable=True)
        if event is None:
            return StepResult(step.step_id, ExecutionStatus.FAILED,
                              message="Expected message/event was not found.", retryable=True)
        assertions = step.assertions
        failures = []
        for assertion in assertions:
            path = str(assertion.get("path") or "")
            current = event
            try:
                for part in path.split("."):
                    current = current[int(part)] if isinstance(current, list) and part.isdigit() else current[part]
            except (KeyError, IndexError, TypeError, ValueError):
                failures.append(path or "(missing path)")
                continue
            if "equals" in assertion and current != assertion["equals"]:
                failures.append(path)
            if "contains" in assertion and str(assertion["contains"]) not in str(current):
                failures.append(path)
        safe_summary = {
            "event_found": True,
            "event_type": str(event.get("type") or event.get("event_type") or "")[:100] if isinstance(event, dict) else "",
            "correlation_id_present": bool(criteria.get("correlation_id")),
            "assertion_count": len(assertions),
            "failed_assertion_count": len(failures),
        }
        return StepResult(
            step.step_id,
            ExecutionStatus.PASSED if not failures else ExecutionStatus.FAILED,
            outputs=safe_summary,
            evidence=[{"type": "message_event", **safe_summary}],
            message="" if not failures else "Message/event assertion failed: " + ", ".join(failures),
        )

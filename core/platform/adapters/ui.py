from __future__ import annotations
from typing import Any
from core.action_registry import TargetNotMappedError, execute_semantic_step
from core.platform.contracts import ExecutionStatus, StepResult, StepSpec

class PlaywrightUIAdapter:
    """Bridge the platform workflow model to AutoTest's verified semantic action registry.

    Each system gets its own Playwright Page, Application Profile and base URL.
    Pages must be created and used inside the same Browser Runner worker context.
    """
    def __init__(self, pages: dict[str, Any], profiles: dict[str, dict[str, Any]],
                 base_urls: dict[str, str], allow_state_changes: bool = False):
        self.pages = pages
        self.profiles = profiles
        self.base_urls = {key: value.rstrip("/") for key, value in base_urls.items()}
        self.allow_state_changes = bool(allow_state_changes)

    async def execute(self, step: StepSpec, context: dict[str, Any]) -> StepResult:
        page = self.pages.get(step.system_id)
        profile = self.profiles.get(step.system_id)
        base_url = self.base_urls.get(step.system_id)
        if page is None or profile is None or not base_url:
            return StepResult(
                step.step_id, ExecutionStatus.BLOCKED,
                message=f"UI session/profile is not configured for system {step.system_id}.",
            )
        semantic_step = {
            "action": step.action,
            "target": step.target,
            "page": str(step.inputs.get("page_id") or step.inputs.get("page") or ""),
            "value": step.inputs.get("value", ""),
            "expected": step.inputs.get("expected", ""),
            "state": step.inputs.get("state", "visible"),
            "milliseconds": step.inputs.get("milliseconds", 500),
            "timeout": step.timeout_seconds * 1000,
            "description": step.description,
        }
        mutating_actions = {"click", "fill", "select_option", "check", "uncheck"}
        if step.action.lower() in mutating_actions and not self.allow_state_changes:
            return StepResult(
                step.step_id, ExecutionStatus.BLOCKED,
                message="UI state-changing actions are disabled for this execution. Enable only for an approved non-production environment.",
            )
        try:
            execute_semantic_step(page, profile, semantic_step, base_url)
            return StepResult(
                step.step_id, ExecutionStatus.PASSED,
                outputs={"url": str(page.url), "system_id": step.system_id},
            )
        except TargetNotMappedError as exc:
            return StepResult(step.step_id, ExecutionStatus.BLOCKED, message=str(exc))
        except AssertionError as exc:
            return StepResult(step.step_id, ExecutionStatus.FAILED, message=str(exc))
        except Exception as exc:
            return StepResult(
                step.step_id, ExecutionStatus.FAILED,
                message=f"Playwright UI error: {type(exc).__name__}.",
            )

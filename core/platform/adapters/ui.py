from __future__ import annotations
from typing import Any, Callable
from core.platform.contracts import ExecutionStatus, StepResult, StepSpec, PlatformValidationError

class PlaywrightUIAdapter:
    """Semantic-target Playwright adapter. The resolver must return verified locators.

    page is a Playwright sync Page owned by the browser worker thread. Do not share
    a page across independent worker processes or execution jobs.
    """
    def __init__(self, page: Any, base_url: str,
                 routes: dict[str, str],
                 target_resolver: Callable[[str, str], Any]):
        self.page, self.base_url = page, base_url.rstrip("/")
        self.routes, self.target_resolver = dict(routes), target_resolver

    def _locator(self, step: StepSpec):
        if not step.target:
            raise PlatformValidationError("UI step requires a semantic target.")
        locator = self.target_resolver(step.system_id, step.target)
        if locator is None:
            raise PlatformValidationError(f"Target is not mapped and verified: {step.target}.")
        return locator

    async def execute(self, step: StepSpec, context: dict[str, Any]) -> StepResult:
        try:
            action = step.action.lower()
            inputs = step.inputs
            if action in {"navigate", "goto"}:
                route_id = str(inputs.get("route_id") or step.target or "")
                path = self.routes.get(route_id)
                if path is None or not str(path).startswith("/") or str(path).startswith("//"):
                    return StepResult(step.step_id, ExecutionStatus.BLOCKED, message="Route is not in the approved profile.")
                self.page.goto(self.base_url + path, wait_until="domcontentloaded", timeout=step.timeout_seconds * 1000)
                return StepResult(step.step_id, ExecutionStatus.PASSED, outputs={"url": self.page.url})
            locator = self._locator(step)
            if action == "click":
                locator.click(timeout=step.timeout_seconds * 1000)
            elif action == "fill":
                locator.fill(str(inputs.get("value", "")), timeout=step.timeout_seconds * 1000)
            elif action == "select_option":
                locator.select_option(inputs.get("value"), timeout=step.timeout_seconds * 1000)
            elif action == "check":
                locator.check(timeout=step.timeout_seconds * 1000)
            elif action == "uncheck":
                locator.uncheck(timeout=step.timeout_seconds * 1000)
            elif action == "expect_visible":
                locator.wait_for(state="visible", timeout=step.timeout_seconds * 1000)
            elif action == "expect_hidden":
                locator.wait_for(state="hidden", timeout=step.timeout_seconds * 1000)
            elif action == "expect_text":
                locator.wait_for(state="visible", timeout=step.timeout_seconds * 1000)
                actual = locator.inner_text(timeout=step.timeout_seconds * 1000)
                expected = str(inputs.get("expected") or "")
                if expected not in actual:
                    return StepResult(step.step_id, ExecutionStatus.FAILED,
                                      outputs={"actual_text": actual[:2000]},
                                      message="Expected text was not present.")
                return StepResult(step.step_id, ExecutionStatus.PASSED,
                                  outputs={"actual_text": actual[:2000]})
            elif action == "expect_url":
                expected = str(inputs.get("expected") or "")
                if expected not in str(self.page.url):
                    return StepResult(step.step_id, ExecutionStatus.FAILED,
                                      outputs={"actual_url": self.page.url},
                                      message="Expected URL fragment was not present.")
            elif action == "wait_for":
                locator.wait_for(state=str(inputs.get("state") or "visible"),
                                 timeout=step.timeout_seconds * 1000)
            else:
                return StepResult(step.step_id, ExecutionStatus.BLOCKED,
                                  message=f"Unsupported UI action: {action}.")
            return StepResult(step.step_id, ExecutionStatus.PASSED,
                              outputs={"url": self.page.url})
        except PlatformValidationError as exc:
            return StepResult(step.step_id, ExecutionStatus.BLOCKED, message=str(exc))
        except Exception as exc:
            return StepResult(step.step_id, ExecutionStatus.FAILED,
                              message=f"UI execution error: {type(exc).__name__}.",
                              retryable=False)

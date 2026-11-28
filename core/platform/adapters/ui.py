from __future__ import annotations
import asyncio
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Callable
from urllib.parse import urlparse

from core.action_registry import TargetNotMappedError, _resolve_page_url, resolve_semantic_locator
from core.platform.contracts import ExecutionStatus, PlatformValidationError, StepResult, StepSpec


class PlaywrightUIAdapter:
    """Async Playwright adapter backed by AutoTest's verified semantic target registry.

    Each system receives its own isolated browser context and Application Profile.
    The caller must create pages through AsyncPlaywrightSessions on the same event loop.
    """
    def __init__(self, pages: dict[str, Any], profiles: dict[str, dict[str, Any]],
                 base_urls: dict[str, str], allow_state_changes: bool = False,
                 evidence_writer: Callable[[str, bytes, dict[str, Any]], Any] | None = None):
        self.pages = pages
        self.profiles = profiles
        self.base_urls = {key: value.rstrip("/") for key, value in base_urls.items()}
        self.allow_state_changes = bool(allow_state_changes)
        self.evidence_writer = evidence_writer
        self._system_locks: dict[str, asyncio.Lock] = {}

    async def execute(self, step: StepSpec, context: dict[str, Any]) -> StepResult:
        # Each system owns one page/context. Serialize actions within that system
        # even when independent DAG nodes run concurrently; different systems remain parallel.
        lock = self._system_locks.setdefault(step.system_id, asyncio.Lock())
        async with lock:
            return await self._execute_serialized(step, context)

    async def _capture_failure(self, step: StepSpec, page: Any) -> list[dict[str, Any]]:
        if self.evidence_writer is None:
            return []
        try:
            image = await page.screenshot(type="png", full_page=True)
            metadata = {"step_id": step.step_id, "system_id": step.system_id, "kind": "failure_screenshot"}
            stored = self.evidence_writer(step.step_id, image, metadata)
            if hasattr(stored, "__await__"):
                stored = await stored
            return [stored] if isinstance(stored, dict) else []
        except Exception:
            return []

    async def _execute_serialized(self, step: StepSpec, context: dict[str, Any]) -> StepResult:
        page = self.pages.get(step.system_id)
        profile = self.profiles.get(step.system_id)
        base_url = self.base_urls.get(step.system_id)
        if page is None or profile is None or not base_url:
            return StepResult(step.step_id, ExecutionStatus.BLOCKED,
                              message=f"UI session/profile is not configured for system {step.system_id}.")
        action = step.action.lower()
        mutating = {"click", "fill", "select_option", "check", "uncheck"}
        if action in mutating and not self.allow_state_changes:
            return StepResult(
                step.step_id, ExecutionStatus.BLOCKED,
                message="UI state-changing actions are disabled. Enable only for an approved non-production execution.",
            )
        inputs = step.inputs
        timeout_ms = step.timeout_seconds * 1000
        page_id = str(inputs.get("page_id") or inputs.get("page") or "")
        try:
            if action in {"navigate", "goto"}:
                route_id = page_id or step.target
                target_url = _resolve_page_url(profile, base_url, route_id)
                base, resolved = urlparse(base_url), urlparse(target_url)
                if (base.scheme, base.netloc) != (resolved.scheme, resolved.netloc):
                    raise PlatformValidationError("Application Profile route escaped the configured origin.")
                response = await page.goto(target_url, wait_until="domcontentloaded", timeout=timeout_ms)
                if response is not None and response.status >= 500:
                    return StepResult(step.step_id, ExecutionStatus.FAILED,
                                      outputs={"url": page.url, "http_status": response.status},
                                      message=f"Business page returned HTTP {response.status}.")
                return StepResult(step.step_id, ExecutionStatus.PASSED,
                                  outputs={"url": page.url, "system_id": step.system_id})

            if action == "expect_url":
                expected = str(inputs.get("expected") or "")
                if not expected or expected not in str(page.url):
                    return StepResult(step.step_id, ExecutionStatus.FAILED,
                                      outputs={"url": page.url}, message="Expected URL fragment was not present.")
                return StepResult(step.step_id, ExecutionStatus.PASSED, outputs={"url": page.url})

            if action == "wait_for" and not step.target:
                milliseconds = max(0, min(int(inputs.get("milliseconds", 500)), 10000))
                await page.wait_for_timeout(milliseconds)
                return StepResult(step.step_id, ExecutionStatus.PASSED)

            if action == "expect_text" and not step.target:
                expected = str(inputs.get("expected") or "")
                actual = await page.locator("body").inner_text(timeout=timeout_ms)
                if not expected or expected not in actual:
                    return StepResult(step.step_id, ExecutionStatus.FAILED,
                                      outputs={"actual_text": actual[:2000]},
                                      message="Expected text was not present in page content.")
                return StepResult(step.step_id, ExecutionStatus.PASSED,
                                  outputs={"actual_text": actual[:2000]})

            if not step.target:
                return StepResult(step.step_id, ExecutionStatus.BLOCKED,
                                  message=f"Semantic target is required for UI action {action}.")
            locator = resolve_semantic_locator(page, profile, step.target, page_id)
            value = inputs.get("value", "")
            if action == "click":
                await locator.click(timeout=timeout_ms)
            elif action == "fill":
                await locator.fill(str(value), timeout=timeout_ms)
            elif action == "select_option":
                await locator.select_option(value, timeout=timeout_ms)
            elif action == "check":
                await locator.check(timeout=timeout_ms)
            elif action == "uncheck":
                await locator.uncheck(timeout=timeout_ms)
            elif action == "expect_visible":
                await locator.wait_for(state="visible", timeout=timeout_ms)
            elif action == "expect_hidden":
                await locator.wait_for(state="hidden", timeout=timeout_ms)
            elif action == "wait_for":
                await locator.wait_for(state=str(inputs.get("state") or "visible"), timeout=timeout_ms)
            elif action in {"expect_text", "assert_state"}:
                actual = await locator.inner_text(timeout=timeout_ms)
                expected = str(inputs.get("expected") or value or "")
                if not expected or expected not in actual:
                    return StepResult(step.step_id, ExecutionStatus.FAILED,
                                      outputs={"actual_text": actual[:2000]},
                                      message="Target did not contain the expected state/text.")
                return StepResult(step.step_id, ExecutionStatus.PASSED,
                                  outputs={"actual_text": actual[:2000]})
            else:
                return StepResult(step.step_id, ExecutionStatus.BLOCKED,
                                  message=f"Unsupported UI action: {action}.")
            return StepResult(step.step_id, ExecutionStatus.PASSED,
                              outputs={"url": page.url, "system_id": step.system_id})
        except TargetNotMappedError as exc:
            return StepResult(step.step_id, ExecutionStatus.BLOCKED, message=str(exc))
        except AssertionError as exc:
            evidence = await self._capture_failure(step, page)
            return StepResult(step.step_id, ExecutionStatus.FAILED, evidence=evidence, message=str(exc))
        except Exception as exc:
            evidence = await self._capture_failure(step, page)
            return StepResult(
                step.step_id, ExecutionStatus.FAILED, evidence=evidence,
                message=f"Playwright UI error: {type(exc).__name__}.",
                retryable=False,
            )


class AsyncPlaywrightSessions:
    """Lifecycle manager for per-system isolated asynchronous browser contexts."""
    def __init__(self, base_urls: dict[str, str], headless: bool = True,
                 viewport: dict[str, int] | None = None,
                 storage_states: dict[str, dict[str, Any]] | None = None):
        self.base_urls = dict(base_urls)
        self.headless = headless
        self.viewport = viewport or {"width": 1280, "height": 800}
        self.storage_states = dict(storage_states or {})
        self.playwright = None
        self.browser = None
        self.contexts: dict[str, Any] = {}
        self.pages: dict[str, Any] = {}

    async def start(self) -> "AsyncPlaywrightSessions":
        from playwright.async_api import async_playwright
        self.playwright = await async_playwright().start()
        self.browser = await self.playwright.chromium.launch(
            headless=self.headless,
            args=[
                "--disable-dev-shm-usage", "--no-zygote",
                "--renderer-process-limit=1",
            ],
        )
        try:
            for system_id, base_url in self.base_urls.items():
                parsed = urlparse(base_url)
                if parsed.scheme != "https" and parsed.hostname not in {"localhost", "127.0.0.1"}:
                    raise PlatformValidationError(f"Remote system {system_id} must use HTTPS.")
                context_options = {
                    "base_url": base_url, "viewport": self.viewport,
                    "ignore_https_errors": False,
                }
                if system_id in self.storage_states:
                    context_options["storage_state"] = self.storage_states[system_id]
                context = await self.browser.new_context(**context_options)
                self.contexts[system_id] = context
                self.pages[system_id] = await context.new_page()
        except Exception:
            await self.close()
            raise
        return self

    async def close(self) -> None:
        for context in list(self.contexts.values()):
            try:
                await context.close()
            except Exception:
                pass
        self.contexts.clear()
        self.pages.clear()
        if self.browser is not None:
            try:
                await self.browser.close()
            finally:
                self.browser = None
        if self.playwright is not None:
            try:
                await self.playwright.stop()
            finally:
                self.playwright = None

    async def __aenter__(self) -> "AsyncPlaywrightSessions":
        return await self.start()

    async def __aexit__(self, exc_type, exc, tb) -> None:
        await self.close()

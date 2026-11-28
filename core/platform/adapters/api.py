from __future__ import annotations
import asyncio
import json
from dataclasses import dataclass, field
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import Request, HTTPRedirectHandler, build_opener
from core.platform.contracts import ExecutionStatus, StepResult, StepSpec, PlatformValidationError

@dataclass(frozen=True)
class APIConnection:
    base_url: str
    allowed_hosts: tuple[str, ...]
    default_headers: dict[str, str] = field(default_factory=dict)
    secret_ref: str = ""
    secret_header: str = "Authorization"
    secret_prefix: str = "Bearer "

_SENSITIVE_MARKERS = ("password", "passwd", "token", "secret", "authorization", "api_key", "apikey", "cookie")
_AUTH_HEADER_MARKERS = ("authorization", "proxy-authorization", "cookie", "host", "connection", "api-key", "apikey", "token", "secret")

def _json_path(value: Any, path: str) -> Any:
    current = value
    for part in str(path).split("."):
        if not isinstance(current, dict) or part not in current:
            raise KeyError(path)
        current = current[part]
    return current

def _redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: ("[REDACTED]" if any(marker in str(key).lower() for marker in _SENSITIVE_MARKERS) else _redact(child)) for key, child in value.items()}
    if isinstance(value, list):
        return [_redact(child) for child in value]
    return value

class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, new_url):
        return None

class RestAPIAdapter:
    """REST adapter with explicit host allowlist and externally resolved credentials."""
    def __init__(self, connections: dict[str, APIConnection],
                 secret_resolver: Callable[[str], str] | None = None,
                 timeout_seconds: int = 30, allow_write: bool = False):
        self.connections = connections
        self.secret_resolver = secret_resolver
        self.timeout_seconds = timeout_seconds
        self.allow_write = allow_write

    @staticmethod
    def build_url(connection: APIConnection, path: str, query: dict[str, Any] | None = None) -> str:
        base = urlparse(connection.base_url)
        if base.username or base.password:
            raise PlatformValidationError("Do not embed credentials in API base_url.")
        if base.scheme != "https" and base.hostname not in {"localhost", "127.0.0.1"}:
            raise PlatformValidationError("API connection must use HTTPS outside localhost.")
        if base.hostname not in connection.allowed_hosts:
            raise PlatformValidationError("Configured API host is not allowlisted.")
        requested = urlparse(path)
        if requested.scheme or requested.netloc or not path.startswith("/") or path.startswith("//"):
            raise PlatformValidationError("API step path must be a relative path beginning with one slash.")
        url = f"{base.scheme}://{base.netloc}{path}"
        if query:
            url += "?" + urlencode(query, doseq=True)
        return url

    async def execute(self, step: StepSpec, context: dict[str, Any]) -> StepResult:
        connection = self.connections.get(step.system_id)
        if connection is None:
            return StepResult(step.step_id, ExecutionStatus.BLOCKED, message="API connection is not configured.")
        inputs = step.inputs
        method = str(inputs.get("method") or ("GET" if step.action.lower() in {"get", "read"} else "POST")).upper()
        if method not in {"GET", "POST", "PUT", "PATCH", "DELETE"}:
            return StepResult(step.step_id, ExecutionStatus.BLOCKED, message="Unsupported HTTP method.")
        if method not in {"GET", "HEAD"} and not self.allow_write:
            return StepResult(step.step_id, ExecutionStatus.BLOCKED, message="Write API execution is disabled for this job.")
        try:
            url = self.build_url(connection, str(inputs.get("path") or ""), inputs.get("query"))
            if any(any(marker in str(key).lower() for marker in _AUTH_HEADER_MARKERS) for key in connection.default_headers):
                raise PlatformValidationError("Authentication/transport headers must be injected through secret_ref, not default_headers.")
            supplied_headers = inputs.get("headers") or {}
            if not isinstance(supplied_headers, dict):
                raise PlatformValidationError("API headers must be an object.")
            if any(any(marker in str(key).lower() for marker in _AUTH_HEADER_MARKERS) for key in supplied_headers):
                raise PlatformValidationError("Workflow cannot override authentication or transport headers.")
            headers = dict(connection.default_headers)
            headers.update({str(k): str(v) for k, v in supplied_headers.items()})
            if connection.secret_ref:
                if self.secret_resolver is None:
                    return StepResult(step.step_id, ExecutionStatus.BLOCKED, message="Secret provider is not configured.")
                secret = self.secret_resolver(connection.secret_ref)
                headers[connection.secret_header] = connection.secret_prefix + secret
            body = inputs.get("body")
            payload = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
            if payload is not None:
                headers.setdefault("Content-Type", "application/json")
            request = Request(url, data=payload, headers=headers, method=method)
        except (PlatformValidationError, TypeError, ValueError) as exc:
            return StepResult(step.step_id, ExecutionStatus.BLOCKED, message=str(exc))

        def send() -> tuple[int, str]:
            try:
                with build_opener(_NoRedirect).open(request, timeout=self.timeout_seconds) as response:
                    return response.status, response.read(2_000_000).decode("utf-8", errors="replace")
            except HTTPError as exc:
                return exc.code, exc.read(2_000_000).decode("utf-8", errors="replace")
        try:
            status_code, text = await asyncio.to_thread(send)
        except (URLError, TimeoutError) as exc:
            return StepResult(step.step_id, ExecutionStatus.FAILED,
                              message=f"API transport error: {type(exc).__name__}.", retryable=True)
        try:
            response_body = json.loads(text) if text else None
        except json.JSONDecodeError:
            response_body = {"raw_text": text[:5000]}
        expected = inputs.get("expected_status", 200)
        allowed = expected if isinstance(expected, list) else [expected]
        passed = status_code in [int(code) for code in allowed]
        assertion_failures = []
        for assertion in step.assertions:
            try:
                actual = _json_path(response_body, str(assertion.get("path") or ""))
            except (KeyError, TypeError):
                assertion_failures.append(str(assertion.get("path") or "missing path"))
                continue
            if "equals" in assertion and actual != assertion["equals"]:
                assertion_failures.append(str(assertion.get("path")) + " did not equal expected value")
            if "contains" in assertion and str(assertion["contains"]) not in str(actual):
                assertion_failures.append(str(assertion.get("path")) + " did not contain expected value")
            if assertion.get("exists") is True and actual is None:
                assertion_failures.append(str(assertion.get("path")) + " was null")
        passed = passed and not assertion_failures
        selected_outputs = {}
        for path in inputs.get("output_paths") or []:
            leaf = str(path).split(".")[-1].lower()
            if any(marker in leaf for marker in _SENSITIVE_MARKERS):
                continue
            try:
                selected_outputs[str(path)] = _json_path(response_body, str(path))
            except (KeyError, TypeError):
                continue
        return StepResult(
            step.step_id, ExecutionStatus.PASSED if passed else ExecutionStatus.FAILED,
            outputs={"status_code": status_code, "values": _redact(selected_outputs)},
            evidence=[{"type": "api_exchange", "method": method, "path": urlparse(url).path, "status_code": status_code}],
            message="" if passed else (
                f"Expected HTTP {allowed}, received {status_code}."
                + (" Assertion failure: " + "; ".join(assertion_failures) if assertion_failures else "")
            ),
            retryable=status_code in {429, 502, 503, 504},
        )

from __future__ import annotations
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import Any

class PlatformValidationError(ValueError):
    """Invalid or unsafe platform definition."""

class ExecutionStatus(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    PASSED = "PASSED"
    FAILED = "FAILED"
    BLOCKED = "BLOCKED"
    SKIPPED = "SKIPPED"
    CANCELLED = "CANCELLED"

_ALLOWED_ADAPTERS = {"ui", "api", "database", "wait", "assertion", "message"}
_FORBIDDEN_MARKERS = ("password", "passwd", "secret", "token", "api_key", "apikey", "authorization", "cookie")

def assert_no_embedded_secrets(value: Any, path: str = "value") -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            normalized = str(key).strip().lower().replace("-", "_")
            is_secret_ref = (
                normalized in {"secret_ref", "secret_reference"}
                or normalized.endswith("_secret_ref")
                or normalized.endswith("_secret_reference")
            )
            is_secret_metadata = normalized in {"secret_header", "secret_prefix"}
            if is_secret_ref and child not in (None, ""):
                if not isinstance(child, str) or not child.startswith("secret://"):
                    raise PlatformValidationError(
                        f"Secret reference at {path}.{key} must use secret://..."
                    )
            elif not is_secret_metadata and any(marker in normalized for marker in _FORBIDDEN_MARKERS):
                raise PlatformValidationError(
                    f"Do not store secrets directly at {path}.{key}; use a secret_ref."
                )
            assert_no_embedded_secrets(child, f"{path}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            assert_no_embedded_secrets(child, f"{path}[{index}]")

@dataclass(frozen=True)
class StepSpec:
    step_id: str
    system_id: str
    module_id: str
    adapter: str
    action: str
    target: str = ""
    depends_on: tuple[str, ...] = ()
    inputs: dict[str, Any] = field(default_factory=dict)
    assertions: tuple[dict[str, Any], ...] = ()
    run_if: str = "all_passed"
    idempotent: bool = False
    max_retries: int = 0
    timeout_seconds: int = 60
    description: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "StepSpec":
        if not isinstance(data, dict):
            raise PlatformValidationError("Workflow step must be an object.")
        assert_no_embedded_secrets(data)
        required = ("step_id", "system_id", "module_id", "adapter", "action")
        missing = [key for key in required if not str(data.get(key) or "").strip()]
        if missing:
            raise PlatformValidationError("Missing fields: " + ", ".join(missing))
        adapter = str(data["adapter"]).strip().lower()
        if adapter not in _ALLOWED_ADAPTERS:
            raise PlatformValidationError(f"Unsupported adapter: {adapter}.")
        run_if = str(data.get("run_if") or "all_passed").lower()
        if run_if not in {"all_passed", "any_failed", "always"}:
            raise PlatformValidationError(f"Invalid run_if: {run_if}.")
        retries, timeout = int(data.get("max_retries", 0)), int(data.get("timeout_seconds", 60))
        if not 0 <= retries <= 5:
            raise PlatformValidationError("max_retries must be between 0 and 5.")
        if not 1 <= timeout <= 3600:
            raise PlatformValidationError("timeout_seconds must be between 1 and 3600.")
        inputs, assertions, dependencies = data.get("inputs") or {}, data.get("assertions") or [], data.get("depends_on") or []
        if not isinstance(inputs, dict) or not isinstance(assertions, list) or not isinstance(dependencies, list):
            raise PlatformValidationError("Invalid inputs/assertions/depends_on type.")
        return cls(
            step_id=str(data["step_id"]).strip(), system_id=str(data["system_id"]).strip(),
            module_id=str(data["module_id"]).strip(), adapter=adapter,
            action=str(data["action"]).strip(), target=str(data.get("target") or ""),
            depends_on=tuple(str(item) for item in dependencies), inputs=inputs,
            assertions=tuple(assertions), run_if=run_if,
            idempotent=bool(data.get("idempotent", False)), max_retries=retries,
            timeout_seconds=timeout, description=str(data.get("description") or ""),
        )

@dataclass(frozen=True)
class WorkflowSpec:
    workflow_id: str
    project_id: str
    name: str
    steps: tuple[StepSpec, ...]
    system_ids: tuple[str, ...] = ()
    fail_fast: bool = False
    max_concurrency: int = 1
    version: int = 1
    profile_versions: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "WorkflowSpec":
        raw = data.get("steps")
        if not isinstance(raw, list) or not raw:
            raise PlatformValidationError("Workflow needs at least one step.")
        steps = tuple(StepSpec.from_dict(item) for item in raw)
        concurrency = int(data.get("max_concurrency", 1))
        if not 1 <= concurrency <= 20:
            raise PlatformValidationError("max_concurrency must be between 1 and 20.")
        systems = tuple(dict.fromkeys(
            [str(x) for x in data.get("system_ids", [])] + [step.system_id for step in steps]
        ))
        profile_versions = data.get("profile_versions") or {}
        if not isinstance(profile_versions, dict):
            raise PlatformValidationError("profile_versions must be an object keyed by system_id.")
        if set(profile_versions) - set(systems):
            raise PlatformValidationError("profile_versions contains a system not used by this workflow.")
        if any(not str(value).strip() for value in profile_versions.values()):
            raise PlatformValidationError("Every profile version reference must be non-empty.")
        return cls(
            workflow_id=str(data.get("workflow_id") or ""),
            project_id=str(data.get("project_id") or ""),
            name=str(data.get("name") or ""), steps=steps, system_ids=systems,
            fail_fast=bool(data.get("fail_fast", False)), max_concurrency=concurrency,
            version=int(data.get("version", 1)),
            profile_versions={str(key): str(value) for key, value in profile_versions.items()},
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "workflow_id": self.workflow_id,
            "project_id": self.project_id,
            "name": self.name,
            "steps": [
                {
                    **step.__dict__,
                    "depends_on": list(step.depends_on),
                    "assertions": list(step.assertions),
                }
                for step in self.steps
            ],
            "system_ids": list(self.system_ids),
            "fail_fast": self.fail_fast,
            "max_concurrency": self.max_concurrency,
            "version": self.version,
            "profile_versions": dict(self.profile_versions),
        }

@dataclass
class StepResult:
    step_id: str
    status: ExecutionStatus
    outputs: dict[str, Any] = field(default_factory=dict)
    evidence: list[dict[str, Any]] = field(default_factory=list)
    message: str = ""
    retryable: bool = False
    attempts: int = 1
    duration_ms: int = 0

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["status"] = self.status.value
        return result

@dataclass
class WorkflowResult:
    workflow_id: str
    status: ExecutionStatus
    step_results: dict[str, StepResult]
    started_at: str
    finished_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "workflow_id": self.workflow_id, "status": self.status.value,
            "step_results": {key: value.to_dict() for key, value in self.step_results.items()},
            "started_at": self.started_at, "finished_at": self.finished_at,
        }

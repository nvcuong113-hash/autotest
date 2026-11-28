from __future__ import annotations
import hashlib
import random
import uuid
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Any
from core.platform.contracts import PlatformValidationError

_NAMESPACE = uuid.UUID("f4d40c98-3edb-4eb9-b2b2-5663ddff8241")

def generate_test_data(fields: list[dict[str, Any]], seed: str) -> dict[str, Any]:
    """Create deterministic, synthetic, non-production test data.

    Supported types: literal, enum, integer, decimal, boolean, uuid, email,
    string and date. Email values always use the reserved example.test domain.
    """
    if not str(seed).strip():
        raise PlatformValidationError("A deterministic test-data seed is required.")
    by_name: dict[str, dict[str, Any]] = {}
    for field in fields:
        name = str(field.get("name") or "").strip()
        if not name or name in by_name:
            raise PlatformValidationError(f"Empty or duplicate test-data field: {name}.")
        by_name[name] = field

    generated: dict[str, Any] = {}
    pending = set(by_name)
    while pending:
        progressed = False
        for name in sorted(pending):
            spec = by_name[name]
            kind = str(spec.get("type") or "literal").lower()
            source = str(spec.get("from_field") or "")
            if source and source not in generated:
                if source not in by_name:
                    raise PlatformValidationError(f"Unknown data dependency: {source}.")
                continue
            raw = spec.get("value")
            digest = hashlib.sha256(f"{seed}:{name}".encode("utf-8")).hexdigest()
            rng = random.Random(int(digest[:16], 16))
            if kind == "literal":
                value = raw
            elif kind == "enum":
                options = spec.get("options") or []
                if not options:
                    raise PlatformValidationError(f"Enum field {name} requires options.")
                value = options[rng.randrange(len(options))]
            elif kind == "integer":
                minimum, maximum = int(spec.get("min", 0)), int(spec.get("max", 100))
                if minimum > maximum:
                    raise PlatformValidationError(f"Invalid integer range for {name}.")
                value = rng.randint(minimum, maximum)
            elif kind == "decimal":
                minimum = Decimal(str(spec.get("min", "0")))
                maximum = Decimal(str(spec.get("max", "100")))
                scale = int(spec.get("scale", 2))
                if minimum > maximum or not 0 <= scale <= 8:
                    raise PlatformValidationError(f"Invalid decimal bounds/scale for {name}.")
                factor = Decimal(10) ** scale
                low, high = int(minimum * factor), int(maximum * factor)
                value = (Decimal(rng.randint(low, high)) / factor).quantize(
                    Decimal(1) / factor, rounding=ROUND_HALF_UP
                )
                value = str(value)
            elif kind == "boolean":
                value = bool(rng.getrandbits(1))
            elif kind == "uuid":
                value = str(uuid.uuid5(_NAMESPACE, f"{seed}:{name}"))
            elif kind == "email":
                value = f"qa-{digest[:12]}@example.test"
            elif kind == "string":
                value = str(spec.get("prefix") or "QA") + "-" + digest[:12].upper()
            elif kind == "date":
                start = date.fromisoformat(str(spec.get("start_date") or "2026-01-01"))
                days = int(spec.get("days_range", 365))
                if not 0 <= days <= 36500:
                    raise PlatformValidationError(f"Invalid days_range for {name}.")
                value = (start + timedelta(days=rng.randint(0, days))).isoformat()
            elif kind == "reference":
                if not source:
                    raise PlatformValidationError(f"Reference field {name} requires from_field.")
                value = generated[source]
            else:
                raise PlatformValidationError(f"Unsupported test-data type: {kind}.")
            if spec.get("required") and value in (None, ""):
                raise PlatformValidationError(f"Required field {name} generated an empty value.")
            generated[name] = value
            pending.remove(name)
            progressed = True
        if not progressed:
            raise PlatformValidationError("Circular or unresolved test-data dependencies: " + ", ".join(sorted(pending)))
    return generated

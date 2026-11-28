from __future__ import annotations
import asyncio
import re
from typing import Any, Callable
from core.platform.contracts import ExecutionStatus, StepResult, StepSpec, PlatformValidationError

_FORBIDDEN_SQL = re.compile(r"\b(insert|update|delete|merge|drop|alter|create|truncate|grant|revoke|copy|call|execute)\b", re.I)

class ReadOnlyDatabaseAdapter:
    """Executes named, pre-reviewed, parameterized SELECT queries only.

    connection_factory must return a connection configured read-only by the DB
    provider. The AI/workflow may select query_id but cannot submit arbitrary SQL.
    """
    def __init__(self, connection_factory: Callable[[str], Any],
                 query_catalog: dict[str, str], row_limit: int = 500,
                 statement_timeout_ms: int = 5000):
        self.connection_factory = connection_factory
        self.query_catalog = dict(query_catalog)
        self.row_limit = max(1, min(int(row_limit), 5000))
        self.statement_timeout_ms = max(100, min(int(statement_timeout_ms), 60000))

    @staticmethod
    def validate_query(sql: str) -> None:
        normalized = str(sql or "").strip()
        if not re.match(r"^(select|with)\b", normalized, re.I):
            raise PlatformValidationError("Only SELECT/CTE queries are allowed.")
        if ";" in normalized or _FORBIDDEN_SQL.search(normalized):
            raise PlatformValidationError("Multiple statements and write/DDL SQL are forbidden.")

    async def execute(self, step: StepSpec, context: dict[str, Any]) -> StepResult:
        query_id = str(step.inputs.get("query_id") or "")
        sql = self.query_catalog.get(query_id)
        if not sql:
            return StepResult(step.step_id, ExecutionStatus.BLOCKED, message="Query is not in the approved catalog.")
        try:
            self.validate_query(sql)
        except PlatformValidationError as exc:
            return StepResult(step.step_id, ExecutionStatus.BLOCKED, message=str(exc))
        params = step.inputs.get("params") or {}
        if not isinstance(params, (dict, tuple, list)):
            return StepResult(step.step_id, ExecutionStatus.BLOCKED, message="SQL parameters must be an object or array.")

        def query():
            connection = self.connection_factory(step.system_id)
            try:
                cursor = connection.cursor()
                # Force the transaction read-only at the database session level,
                # in addition to validating the pre-approved query text.
                cursor.execute("SET TRANSACTION READ ONLY")
                cursor.execute("SELECT set_config('statement_timeout', %s, true)", (str(self.statement_timeout_ms),))
                cursor.execute(sql, params)
                columns = [item[0] for item in (cursor.description or [])]
                rows = cursor.fetchmany(self.row_limit)
                return columns, [dict(zip(columns, row)) for row in rows]
            finally:
                connection.close()
        try:
            columns, rows = await asyncio.to_thread(query)
        except Exception as exc:
            return StepResult(step.step_id, ExecutionStatus.FAILED, message=f"Database query error: {type(exc).__name__}.")
        expected_count = step.inputs.get("expected_row_count")
        passed = expected_count is None or len(rows) == int(expected_count)
        output_columns = step.inputs.get("output_columns") or []
        if output_columns and not set(output_columns).issubset(set(columns)):
            return StepResult(step.step_id, ExecutionStatus.BLOCKED, message="Requested output_columns are not in the approved query result.")
        sensitive_markers = ("password", "token", "secret", "credential", "authorization", "ssn")
        if any(any(marker in str(column).lower() for marker in sensitive_markers) for column in output_columns):
            return StepResult(step.step_id, ExecutionStatus.BLOCKED, message="Sensitive columns cannot be exported to workflow context.")
        # Do not export whole database rows by default. Only explicitly selected columns
        # can be handed to downstream workflow steps.
        selected_rows = (
            [{column: row.get(column) for column in output_columns} for row in rows]
            if output_columns else []
        )
        assertions_failed = []
        for assertion in step.assertions:
            column = str(assertion.get("column") or "")
            if column not in columns:
                assertions_failed.append(f"Unknown column: {column}")
                continue
            matches = [row.get(column) for row in rows]
            if "equals" in assertion and not any(value == assertion["equals"] for value in matches):
                assertions_failed.append(f"No row matched {column}=expected")
            if "contains" in assertion and not any(str(assertion["contains"]) in str(value) for value in matches):
                assertions_failed.append(f"No row contained expected value in {column}")
        passed = passed and not assertions_failed
        return StepResult(
            step.step_id, ExecutionStatus.PASSED if passed else ExecutionStatus.FAILED,
            outputs={"columns": columns, "rows": selected_rows, "row_count": len(rows)},
            evidence=[{"type": "database_read", "query_id": query_id, "row_count": len(rows)}],
            message="" if passed else (
                f"Expected {expected_count} rows, received {len(rows)}."
                + (" " + "; ".join(assertions_failed) if assertions_failed else "")
            ),
        )

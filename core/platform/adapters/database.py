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
                 query_catalog: dict[str, str], row_limit: int = 500):
        self.connection_factory = connection_factory
        self.query_catalog = dict(query_catalog)
        self.row_limit = max(1, min(int(row_limit), 5000))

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
        return StepResult(
            step.step_id, ExecutionStatus.PASSED,
            outputs={"columns": columns, "rows": rows, "row_count": len(rows)},
            evidence=[{"type": "database_read", "query_id": query_id, "row_count": len(rows)}],
        )

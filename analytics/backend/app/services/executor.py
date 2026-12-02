"""Guarded execution of analytical SELECTs."""
from __future__ import annotations

import logging
import time
import uuid
from dataclasses import dataclass, field

from sqlalchemy import text
from sqlalchemy.orm import Session

from .. import models as m
from ..config import get_settings
from ..db import get_readonly_engine
from .naming import q
from .warehouse import to_jsonable


class QueryExecutionError(RuntimeError):
    pass


log = logging.getLogger(__name__)

# Errors about the query's own text are shown as the database words them (first line): they name only what the query
# wrote and are what a person, or the assistant repairing its SQL, needs. Everything else gets a generic message with a
# reference, and the full text goes to the server log (security review S8).
_SHOWN = {
    "42601",   # syntax_error: 'syntax error at or near "X"'
    "42703",   # undefined_column
    "42P01",   # undefined_table
    "42883",   # undefined_function
    "42803",   # grouping_error
    "42702",   # ambiguous_column
    "42725",   # ambiguous_function
    "42804",   # datatype_mismatch
    "42P10",   # invalid_column_reference
    "42P18",   # indeterminate_datatype
    "42846",   # cannot_coerce
    "42809",   # wrong_object_type
    "22012",   # division_by_zero
    "22003",   # numeric_value_out_of_range
    "22008",   # datetime_field_overflow
    "22007",   # invalid_datetime_format (the value is cut off below)
    "22P02",   # invalid_text_representation (the value is cut off below)
    "2201B",   # invalid_regular_expression
}
_VALUE_AFTER_COLON = {"22007", "22P02"}   # 'invalid input syntax for type integer: "<a value from the data>"'


def client_message(e: Exception, timeout_ms: int | None = None) -> str:
    """What the client is told about a failed query; the full database text goes to the server log only."""
    orig = getattr(e, "orig", e)
    full = str(orig).strip()
    first = full.split("\n")[0][:300]
    code = getattr(orig, "sqlstate", None) or getattr(getattr(orig, "diag", None), "sqlstate", None)
    if code == "57014" or "statement timeout" in first:
        return f"The query took longer than {(timeout_ms or 0) / 1000:g}s and was cancelled"
    if code == "25006" or "read-only transaction" in first:
        return "The query tried to modify data, which is not allowed"
    if code in _SHOWN:
        if code in _VALUE_AFTER_COLON and ":" in first:
            first = first.split(":", 1)[0]
        return first
    ref = uuid.uuid4().hex[:8]
    log.warning("Query failed (reference %s, sqlstate %s): %s", ref, code, full[:2000])
    if code == "42501":
        return f"The query was refused: it reads something this workspace has no access to (reference {ref})"
    if code == "55P03":
        return f"The data is being refreshed right now; please try again in a moment (reference {ref})"
    return f"The query could not be run (reference {ref}; details in the server log)"


@dataclass
class Result:
    columns: list[str]
    rows: list[list]
    row_count: int
    truncated: bool
    duration_ms: float
    sql: str
    params: dict = field(default_factory=dict)


def run_readonly(sql: str, params: dict, schema: str, timeout_ms: int | None = None, row_limit: int | None = None) -> Result:
    """Execute inside a READ ONLY transaction with a statement timeout and the workspace search_path."""
    settings = get_settings()
    timeout_ms = int(timeout_ms or settings.query_timeout_ms)
    row_limit = int(row_limit or settings.query_row_limit)
    engine = get_readonly_engine()
    start = time.perf_counter()
    with engine.connect() as conn:
        trans = conn.begin()
        try:
            conn.execute(text("SET TRANSACTION READ ONLY"))
            conn.execute(text(f"SET LOCAL statement_timeout = {timeout_ms}"))
            # a table being replaced by a sync is locked while it loads: wait for it (within the statement timeout)
            conn.execute(text("SET LOCAL lock_timeout = 10000"))
            conn.execute(text("SET LOCAL work_mem = '64MB'"))
            conn.execute(text(f"SET LOCAL search_path = {q(schema)}"))
            res = conn.execute(text(sql), params)
            cols = list(res.keys())
            raw = res.fetchmany(row_limit + 1)
        except Exception as e:
            trans.rollback()
            raise QueryExecutionError(client_message(e, timeout_ms)) from e
        trans.rollback()  # nothing to commit: read-only
    truncated = len(raw) > row_limit
    rows = [[to_jsonable(v) for v in r] for r in raw[:row_limit]]
    return Result(cols, rows, len(rows), truncated, round((time.perf_counter() - start) * 1000, 1), sql, params)


def log_query(db: Session, workspace_id: int, user: str, source: str, sql: str, status: str,
              error: str = "", duration_ms: float = 0, row_count: int = 0) -> None:
    db.add(m.QueryLog(workspace_id=workspace_id, user_email=user, source=source, sql=sql[:20000], status=status,
                      error=error[:2000], duration_ms=duration_ms, row_count=row_count))
    db.commit()

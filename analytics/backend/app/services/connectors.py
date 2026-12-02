"""External SQL database connectors.

Extensible registry: each connector kind knows how to build a SQLAlchemy URL and how to list tables.
Credentials: a connector stores host/database/user plus EITHER the name of an environment variable
holding the password (`password_env`) OR a password encrypted with ELLEMENTRY_SECRET_KEY (Fernet). Plaintext
passwords are never persisted, and never returned by the API. PostgreSQL also honours pgpass.conf.
"""
from __future__ import annotations

import logging
import os
import re
from datetime import datetime, timezone
from urllib.parse import quote_plus

import pandas as pd
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import URL, Engine
from sqlalchemy.orm import Session

from .. import models as m

MAX_IMPORT_ROWS = 2_000_000
log = logging.getLogger(__name__)


def cap_note(df) -> str | None:
    """The warning for a table read_table cut at MAX_IMPORT_ROWS, or None (2 Dec 2026 review, B3)."""
    cap = df.attrs.get("truncated_at") if df is not None else None
    return (f"Only the first {cap:,} rows were imported: the source table has more, and imports stop at {cap:,} rows"
            if cap else None)


class ConnectorError(ValueError):
    pass


def _fernet():
    key = os.environ.get("ELLEMENTRY_SECRET_KEY")
    if not key:
        return None
    from cryptography.fernet import Fernet

    return Fernet(key.encode() if isinstance(key, str) else key)


def encrypt_password(pw: str) -> str:
    f = _fernet()
    if not f:
        raise ConnectorError("To save a password, set ELLEMENTRY_SECRET_KEY (see README) or use a password environment variable / pgpass")
    return f.encrypt(pw.encode()).decode()


PASSWORD_ENV_PREFIX = "ELLEMENTRY_CONN_"
_ENV_NAME = re.compile(r"^ELLEMENTRY_CONN_[A-Z0-9_]{1,60}$")


def _check_env_name(name: str) -> None:
    # Only dedicated variables may be referenced; otherwise a connector pointed at an attacker's host
    # could be used to send out unrelated server secrets (LLM_API_KEY, ELLEMENTRY_SECRET_KEY, ...).
    if not _ENV_NAME.match(name or ""):
        raise ConnectorError(f"Password variables must be named {PASSWORD_ENV_PREFIX}<NAME> (upper case), e.g. ELLEMENTRY_CONN_ERP_PASSWORD")


def _env_value(name: str) -> str | None:
    """Process environment first, then backend/.env (pydantic only loads declared settings from it)."""
    if name in os.environ:
        return os.environ[name]
    from dotenv import dotenv_values

    from ..config import BACKEND_DIR

    return dotenv_values(os.path.join(BACKEND_DIR, ".env")).get(name)


def _password(cfg: dict) -> str | None:
    if cfg.get("password_env"):
        _check_env_name(cfg["password_env"])
        val = _env_value(cfg["password_env"])
        if val is None:
            raise ConnectorError(f"Environment variable {cfg['password_env']} is not set")
        return val
    if cfg.get("password_encrypted"):
        f = _fernet()
        if not f:
            raise ConnectorError("ELLEMENTRY_SECRET_KEY is required to decrypt the saved password")
        return f.decrypt(cfg["password_encrypted"].encode()).decode()
    return None


class BaseConnector:
    kind = "base"
    label = "Base"
    default_schema: str | None = None

    def __init__(self, cfg: dict):
        self.cfg = cfg

    def url(self) -> URL | str:
        raise NotImplementedError

    def engine(self) -> Engine:
        return create_engine(self.url(), pool_pre_ping=True, connect_args=self.connect_args())

    def connect_args(self) -> dict:
        return {}

    def list_tables(self) -> list[dict]:
        eng = self.engine()
        try:
            insp = inspect(eng)
            schemas = [self.cfg.get("schema")] if self.cfg.get("schema") else [s for s in insp.get_schema_names()
                                                                                if s not in ("information_schema", "pg_catalog", "pg_toast")
                                                                                and not s.startswith("pg_temp") and not s.startswith("pg_toast")]
            out = []
            for s in schemas:
                for t in insp.get_table_names(schema=s):
                    out.append({"schema": s, "table": t, "type": "table"})
                for v in insp.get_view_names(schema=s):
                    out.append({"schema": s, "table": v, "type": "view"})
            return out
        finally:
            eng.dispose()

    SYSTEM_SCHEMAS = ("information_schema", "pg_catalog", "pg_toast", "mysql", "performance_schema", "sys")

    def check_schema(self, schema: str | None) -> None:
        """Only what list_tables shows may be read: never a system schema (password hashes live in pg_catalog), and
        only the connector's own schema when it is set. The source login's permissions are not relied on (Phase 8)."""
        s = (schema or "").strip().lower()
        if s in self.SYSTEM_SCHEMAS or s.startswith(("pg_temp", "pg_toast")):
            raise ConnectorError(f"Schema {schema} is a system schema and can't be read")
        own = self.cfg.get("schema")
        if own and schema and schema != own:
            raise ConnectorError(f"This connection only reads schema {own}")

    def read_table(self, schema: str | None, table: str, limit: int | None = None) -> pd.DataFrame:
        self.check_schema(schema)
        eng = self.engine()
        try:
            insp = inspect(eng)
            valid = set(insp.get_table_names(schema=schema)) | set(insp.get_view_names(schema=schema))
            if table not in valid:
                raise ConnectorError(f"Table {table} not found")
            prep = eng.dialect.identifier_preparer
            ref = (prep.quote_schema(schema) + "." if schema else "") + prep.quote(table)
            sql = f"SELECT * FROM {ref}"
            lim = min(limit or MAX_IMPORT_ROWS, MAX_IMPORT_ROWS)
            capped = limit is None or limit > MAX_IMPORT_ROWS   # a full read: fetch one row more to see the cap was hit
            with eng.connect() as conn:
                self.begin_readonly(conn)
                df = pd.read_sql(text(f"SELECT * FROM ({sql}) t LIMIT {int(lim) + (1 if capped else 0)}"), conn)
            if capped and len(df) > lim:
                df = df.iloc[:lim].copy()
                df.attrs["truncated_at"] = int(lim)
                log.warning("Table %s has more than %s rows; only the first %s were read", ref, f"{lim:,}", f"{lim:,}")
            return df
        finally:
            eng.dispose()

    def begin_readonly(self, conn) -> None:
        pass

    def column_types(self, schema: str | None, table: str) -> dict[str, str]:
        """Ellementry data types declared by the source schema (reliable even when the table is empty)."""
        from sqlalchemy import types as T

        self.check_schema(schema)

        eng = self.engine()
        try:
            cols = inspect(eng).get_columns(table, schema=schema)
        finally:
            eng.dispose()
        out = {}
        for c in cols:
            t = c["type"]
            if isinstance(t, T.Boolean):
                out[c["name"]] = "boolean"
            elif isinstance(t, T.Integer):
                out[c["name"]] = "integer"
            elif isinstance(t, (T.Numeric, T.Float)):
                out[c["name"]] = "decimal"
            elif isinstance(t, T.DateTime):
                out[c["name"]] = "datetime"
            elif isinstance(t, T.Date):
                out[c["name"]] = "date"
            else:
                out[c["name"]] = "text"
        return out


class PostgresConnector(BaseConnector):
    kind = "postgresql"
    label = "PostgreSQL"

    def url(self):
        c = self.cfg
        return URL.create("postgresql+psycopg", username=c.get("user") or None, password=_password(c),
                          host=c.get("host") or "localhost", port=int(c.get("port") or 5432), database=c.get("database"))

    def connect_args(self):
        return {"connect_timeout": 10, "options": "-c default_transaction_read_only=on -c statement_timeout=600000"}

    def begin_readonly(self, conn):
        conn.execute(text("SET TRANSACTION READ ONLY"))


class GenericSQLAlchemyConnector(BaseConnector):
    """Any database with an installed SQLAlchemy driver (MySQL, SQL Server, SQLite, Snowflake, ...)."""

    kind = "sqlalchemy"
    label = "Other SQL (SQLAlchemy URL)"

    def url(self):
        raw = self.cfg.get("url", "")
        if not raw or "://" not in raw:
            raise ConnectorError("Provide a SQLAlchemy URL such as mysql+pymysql://user@host/db")
        pw = _password(self.cfg)
        if pw is not None and "@" in raw:
            scheme, rest = raw.split("://", 1)
            userinfo, host = rest.split("@", 1)
            if ":" not in userinfo:
                raw = f"{scheme}://{userinfo}:{quote_plus(pw)}@{host}"
        return raw


REGISTRY: dict[str, type[BaseConnector]] = {c.kind: c for c in (PostgresConnector, GenericSQLAlchemyConnector)}


def get_connector(conn: m.Connector) -> BaseConnector:
    cls = REGISTRY.get(conn.kind)
    if not cls:
        raise ConnectorError(f"Unknown connector type {conn.kind}")
    return cls(conn.config or {})


def sanitize_config(kind: str, cfg: dict) -> dict:
    if kind not in REGISTRY:
        raise ConnectorError(f"Unknown connector type {kind}")
    allowed = {"host", "port", "database", "user", "schema", "url", "password_env"}
    out = {k: v for k, v in cfg.items() if k in allowed and v not in (None, "")}
    if out.get("password_env"):
        _check_env_name(out["password_env"])
    if cfg.get("password"):
        out["password_encrypted"] = encrypt_password(cfg["password"])
    if kind == "sqlalchemy" and "url" in out:
        u = out["url"]
        if "://" in u and "@" in u.split("://", 1)[1] and ":" in u.split("://", 1)[1].split("@", 1)[0]:
            raise ConnectorError("Do not put the password in the URL; use a password environment variable or saved password")
    return out


def public_config(cfg: dict) -> dict:
    out = {k: v for k, v in (cfg or {}).items() if k != "password_encrypted"}
    out["has_saved_password"] = bool((cfg or {}).get("password_encrypted"))
    return out


def test_connection(conn: m.Connector) -> dict:
    c = get_connector(conn)
    try:
        eng = c.engine()
        with eng.connect() as cx:
            cx.execute(text("SELECT 1"))
        eng.dispose()
        status = "ok"
    except ConnectorError:
        raise
    except Exception as e:
        status = f"error: {str(getattr(e, 'orig', e)).splitlines()[0][:300]}"
    conn.last_tested_at = datetime.now(timezone.utc)
    conn.last_status = status
    return {"status": status}


def content_hash(df) -> str | None:
    """A fingerprint of a table's columns, types and every value (None when a value can't be hashed)."""
    import hashlib

    import pandas as pd

    try:
        h = hashlib.sha256()
        h.update(repr([(str(c), str(t)) for c, t in df.dtypes.items()]).encode())
        h.update(pd.util.hash_pandas_object(df, index=False).values.tobytes())
        return h.hexdigest()
    except (TypeError, ValueError):
        return None


def sync_dataset(db: Session, ws: m.Workspace, ds: m.Dataset, force: bool = True) -> dict:
    """Copy the source table into the workspace. With force=False (the scheduled syncs) an unchanged source is not
    written again: replacing a table locks it while it loads, and dashboards reading it would have to wait (Phase 8)."""
    from datetime import datetime, timezone

    from .datasets import import_dataframe

    src = ds.source_info or {}
    conn = db.get(m.Connector, src.get("connector_id"))
    if not conn:
        raise ConnectorError("The connector for this dataset was deleted")
    c = get_connector(conn)
    df = c.read_table(src.get("source_schema"), src["source_table"])
    try:
        types = c.column_types(src.get("source_schema"), src["source_table"])
    except Exception:  # some drivers cannot reflect views; new columns then fall back to inference
        types = None
    fp = content_hash(df)
    if not force and fp and src.get("content_hash") == fp:
        ds.last_refreshed_at = datetime.now(timezone.utc)
        db.commit()
        return _with_cap({"rows": int(len(df)), "unchanged": True}, df)
    import_dataframe(db, ws, ds.name, df, "connector", src, dataset=ds, source_types=types)
    info = {**(ds.source_info or {}), "content_hash": fp}
    info.pop("truncated_at", None)
    if df.attrs.get("truncated_at"):
        info["truncated_at"] = df.attrs["truncated_at"]   # kept so the dataset still shows it was cut
    ds.source_info = info
    db.commit()
    return _with_cap({"rows": int(len(df)), "unchanged": False}, df)


def _with_cap(res: dict, df) -> dict:
    note = cap_note(df)
    res["truncated"] = bool(note)
    if note:
        res["warning"] = note
    return res

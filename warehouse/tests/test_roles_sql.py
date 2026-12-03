"""Security review S7 (2 Dec 2026): sql/995_roles.sql holds the roles, grants and REVOKEs in code, and the transform keeps
the owners right. The static checks read the file only (no database). With DW_TEST_DATABASE set (a disposable database
built with build_db.sh), the grants are also checked in that database, read-only."""
import os
import re
from pathlib import Path

import pytest

from transform import __main__ as T

HERE = Path(__file__).resolve().parents[1]
SQL = (HERE / "sql" / "995_roles.sql").read_text(encoding="utf-8")
CODE = re.sub(r"\s+", " ", re.sub(r"--[^\n]*", "", SQL)).upper()      # comments out, one line, upper case
FORBIDDEN = ["raw", "stg", "core", "meta", "ref", "app"]                  # no USAGE for ellementry_metrics


def has(stmt: str) -> bool:
    return re.sub(r"\s+", " ", stmt).upper() in CODE


def test_revokes_from_public():
    assert has("REVOKE CONNECT ON DATABASE %I FROM PUBLIC', current_database()")
    for s in ["raw", "stg", "core", "meta", "ref", "insight", "app"]:
        assert has(f"REVOKE ALL ON SCHEMA {s} FROM PUBLIC"), s


def test_metrics_reads_mart_only():
    assert has("GRANT CONNECT ON DATABASE %I TO ellementry_metrics', current_database()")
    assert has("GRANT USAGE ON SCHEMA mart TO ellementry_metrics")
    assert has("GRANT SELECT ON ALL TABLES IN SCHEMA mart TO ellementry_metrics")
    assert has("ALTER DEFAULT PRIVILEGES FOR ROLE dw_owner IN SCHEMA mart GRANT SELECT ON TABLES TO ellementry_metrics")
    # every GRANT to ellementry_metrics is on mart or the database, never on another schema
    for stmt in [s for s in CODE.split(";") if "TO ELLEMENTRY_METRICS" in s]:
        assert "SCHEMA MART" in stmt or "ON DATABASE" in stmt, stmt
    for s in FORBIDDEN + ["insight"]:
        assert not re.search(rf"\bSCHEMA {s.upper()}\b[^;]* TO ELLEMENTRY_METRICS", CODE), s


def test_app_keeps_what_it_has_today():
    assert has("GRANT USAGE ON SCHEMA app TO ellementry_app")
    assert has("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA app TO ellementry_app")
    assert has("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA app TO ellementry_app")
    assert has("CREATE ROLE ellementry_app NOLOGIN")


def test_no_passwords():
    assert "PASSWORD" not in CODE and "ENCRYPTED" not in CODE
    assert not re.search(r"(?i)password\s*=|scram-sha-256\$|md5[0-9a-f]{32}", SQL)


def test_roles_are_created_only_when_missing():
    for role in ["dw_owner", "ellementry_metrics", "ellementry_app"]:
        assert has(f"IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{role}') THEN CREATE ROLE {role}"), role


def test_ownership_goes_to_dw_owner():
    for catalog in ["PG_CLASS", "PG_PROC", "PG_TYPE", "PG_NAMESPACE"]:
        assert f"FROM {catalog}" in CODE, catalog
    assert CODE.count("OWNER TO DW_OWNER") >= 4
    assert "<> 'DW_OWNER'::REGROLE" in CODE
    # the same schemas as the transform's check
    listed = re.search(r"WAREHOUSE_SCHEMAS TEXT\[\] := ARRAY\[([^\]]*)\]", CODE).group(1)
    assert sorted(x.strip(" '").lower() for x in listed.split(",")) == sorted(T.WAREHOUSE_SCHEMAS)


def test_schema_version_row_is_the_next_one():
    # 995 took 2.31, the version after the newest migration of its day (2.30). Later migrations take the next numbers
    # (390 is 2.32, 3 Dec 2026), so: 995 records 2.31, no other migration uses it, and the newest before it is 2.30.
    versions = []
    for f in (HERE / "sql").glob("*.sql"):
        if f.name not in ("995_roles.sql",):
            versions += [tuple(map(int, v.split("."))) for v in
                         re.findall(r"VALUES\s*\('(\d+\.\d+)',\s*'\d{3}_", f.read_text(encoding="utf-8"))]
    assert (2, 31) not in versions
    assert max(v for v in versions if v < (2, 31)) == (2, 30)
    assert re.search(r"VALUES \('2\.31', '995_roles\.sql', '[^']+'\) ON CONFLICT \(migration_file\) DO NOTHING",
                     re.sub(r"\s+", " ", SQL))


def test_build_runs_995_last():
    files = re.findall(r"\b\d{3}_\w+\.sql\b", (HERE / "build_db.sh").read_text(encoding="utf-8"))
    assert files[-2:] == ["990_column_definitions.sql", "995_roles.sql"]


# ---- the transform builds as dw_owner only when it is safe

class FakeConn:
    def __init__(self, user="postgres", exists=True, member=True, not_owned=0):
        # matched in this order: the pg_has_role query also names current_user
        self.answers = {"pg_has_role": (member,), "nspowner": (not_owned,), "current_user": (user, exists)}
        self.executed, self.commits, self.rollbacks = [], 0, 0

    def execute(self, query, params=None):
        text = query if isinstance(query, str) else repr(query)
        self.executed.append(text)
        row = next((v for k, v in self.answers.items() if k in text), None)
        return type("Cur", (), {"fetchone": lambda _self: row})()

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


def test_superuser_sets_role_when_every_object_is_dw_owners():
    c = FakeConn()
    assert T.use_owner_role(c) == "dw_owner"
    assert any("SET ROLE" in q and "dw_owner" in q for q in c.executed) and c.commits == 1   # committed: survives rollback


@pytest.mark.parametrize("kw, role", [({"not_owned": 52}, "postgres"),     # before 995: as before, with a note
                                      ({"exists": False}, "postgres"),
                                      ({"member": False}, "postgres"),
                                      ({"user": "dw_owner"}, "dw_owner")])
def test_no_set_role_when_unsafe_or_not_needed(kw, role, capsys):
    c = FakeConn(**kw)
    assert T.use_owner_role(c) == role
    assert not any("SET ROLE" in q for q in c.executed) and c.commits == 0
    if kw.get("not_owned"):
        assert "995_roles.sql" in capsys.readouterr().out


# ---- in a real (disposable) database: read-only checks

DB = os.environ.get("DW_TEST_DATABASE")


@pytest.mark.skipif(not DB, reason="set DW_TEST_DATABASE to a disposable database")
def test_metrics_has_no_usage_outside_mart_in_the_database():
    import psycopg
    with psycopg.connect(dbname=DB, autocommit=True) as c:
        c.execute("SET default_transaction_read_only = on")
        if not c.execute("SELECT 1 FROM pg_roles WHERE rolname = 'ellementry_metrics'").fetchone():
            pytest.skip("no ellementry_metrics role in this cluster")
        rows = c.execute("SELECT nspname, has_schema_privilege('ellementry_metrics', oid, 'USAGE') FROM pg_namespace "
                         "WHERE nspname = ANY(%s)", (FORBIDDEN + ["insight", "mart"],)).fetchall()
        usage = dict(rows)
        assert usage.pop("mart") is True
        assert not [s for s, u in usage.items() if u], usage
        missing = c.execute("SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                            "WHERE n.nspname = 'mart' AND c.relkind IN ('r','v','m','p','f') "
                            "AND NOT has_table_privilege('ellementry_metrics', c.oid, 'SELECT')").fetchone()[0]
        assert missing == 0

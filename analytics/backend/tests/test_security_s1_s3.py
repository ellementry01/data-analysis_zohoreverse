"""Security review 2 Dec 2026 (docs/PRE_CLOUD_CHECKLIST.md, "Phase 4 results").

S1: functions are an allow-list: nothing that runs a SQL string (ts_stat, ts_rewrite, query_to_xml, ...) passes
    validate_select; query tables are probed, read, profiled and counted on the read-only path, and their views are
    created WITH (security_invoker = true).
S3: in google mode only platform admins create workspaces (dev mode unchanged).
"""
import pytest
from sqlalchemy import text

from app import models as m
from app.config import get_settings
from app.db import SessionLocal, get_engine
from app.services import datasets as dsvc
from app.services.sql_safety import SAFE_FUNCTIONS, UnsafeSQLError, validate_select

from conftest import api, upload_csv
from test_identity import DOMAIN, google, sign_in, spaces  # noqa: F401  (google and spaces are pytest fixtures)

SCHEMA = "ws_s1test"
ALLOWED = {"sales", "products"}
STEAL = "SELECT email FROM ellementry_meta.users"


def bad(sql: str) -> str:
    with pytest.raises(UnsafeSQLError) as ei:
        validate_select(sql, SCHEMA, ALLOWED)
    return str(ei.value)


# ----------------------------------------------------------------------------------------------- S1: SQL strings

@pytest.mark.parametrize("sql", [
    f"SELECT ts_stat('{STEAL}')",
    f"SELECT * FROM sales WHERE ts_stat('{STEAL}') IS NOT NULL",
    f"SELECT (ts_stat('{STEAL}')).word FROM sales",
    f"SELECT ts_rewrite('a'::tsquery, '{STEAL}')",
    f"SELECT ts_rewrite(to_tsquery('a'), '{STEAL}')",
    f"SELECT * FROM sales s JOIN LATERAL ts_stat('{STEAL}') x ON true",
])
def test_ts_stat_and_ts_rewrite_are_refused(sql):
    assert "not allowed" in bad(sql)


@pytest.mark.parametrize("sql", [
    f"SELECT \"ts_stat\"('{STEAL}')",
    f"SELECT \"TS_STAT\"('{STEAL}')",
    f"SELECT \"Ts_Rewrite\"('a'::tsquery, '{STEAL}')",
    f"SELECT \"query_to_xml\"('{STEAL}', true, true, '')",
    f"SELECT pg_catalog.ts_stat('{STEAL}')",
    f"SELECT \"pg_catalog\".\"ts_stat\"('{STEAL}')",
    "SELECT pg_catalog.upper(sku) FROM sales",           # schema-qualified calls are refused even for safe names
    "SELECT \"pg_catalog\".\"upper\"(sku) FROM sales",
    "SELECT \"my_func\"(sku) FROM sales",
])
def test_quoted_and_qualified_function_names_are_refused(sql):
    bad(sql)


@pytest.mark.parametrize("sql", [
    "SELECT \"upper\"(sku) FROM sales",                  # a quoted name that lower-cases into the allow-list is fine
    "SELECT \"SUM\"(amount) FROM sales",
])
def test_quoted_names_on_the_allow_list_are_accepted(sql):
    assert validate_select(sql, SCHEMA, ALLOWED)


@pytest.mark.parametrize("sql", [
    f"SELECT query_to_xml('{STEAL}', true, true, '')",
    f"SELECT query_to_xml_and_xmlschema('{STEAL}', true, true, '')",
    f"SELECT query_to_xmlschema('{STEAL}', true, true, '')",
    "SELECT cursor_to_xml('c', 1, false, false, '')",
    "SELECT table_to_xml('ellementry_meta.users', true, true, '')",
    "SELECT table_to_xml_and_xmlschema('ellementry_meta.users', true, true, '')",
    "SELECT schema_to_xml('ellementry_meta', true, true, '')",
    "SELECT database_to_xml(true, true, '')",
    f"SELECT xpath('/row', query_to_xml('{STEAL}', true, true, ''))",
    "SELECT xpath('/a', '<a/>'::xml)",
    "SELECT * FROM dblink('host=evil', 'select 1') AS t(x int)",
    "SELECT dblink('host=evil', 'select 1')",
    "SELECT dblink_exec('host=evil', 'drop table x')",
    "SELECT lo_import('/etc/passwd')",
    "SELECT lo_get(1)",
    "SELECT pg_read_file('/etc/passwd')",
    "SELECT pg_sleep(10)",
    "SELECT pg_stat_file('x')",
    "SELECT set_config('statement_timeout', '0', false)",
    "SELECT current_setting('data_directory')",
    "SELECT txid_current()",
    "SELECT txid_current_snapshot()",
    "SELECT generate_series(1, 1000000000)",
    "SELECT * FROM generate_series(1, 10)",
    "SELECT repeat('x', 1000000000)",
    "SELECT version()",
    "SELECT current_user",
    "SELECT session_user",
    "SELECT user",
    "SELECT current_schema",
    "SELECT current_database()",
    "SELECT current_query()",
    "SELECT nextval('seq')",
    "SELECT has_table_privilege('ellementry_meta.users', 'select')",
    "SELECT to_regclass('ellementry_meta.users')",
    "SELECT 'ellementry_meta.users'::regclass",
    "SELECT CAST('ellementry_meta.users' AS regclass)",
    "SELECT to_tsvector('x')",
    "SELECT json_populate_record(null::sales, '{}')",
    "SELECT some_unknown_function(sku) FROM sales",
    "SELECT format_type(1, 1)",
    "SELECT inet_server_addr()",
])
def test_every_function_that_runs_sql_or_reads_the_server_is_refused(sql):
    bad(sql)


@pytest.mark.parametrize("name", ["ts_stat", "ts_rewrite", "query_to_xml", "query_to_xml_and_xmlschema", "cursor_to_xml",
                                  "table_to_xml", "schema_to_xml", "database_to_xml", "xpath", "xmlexists", "dblink",
                                  "dblink_exec", "lo_import", "lo_export", "set_config", "current_setting", "txid_current",
                                  "pg_sleep", "pg_read_file", "generate_series", "repeat", "version", "current_user"])
def test_none_of_them_is_on_the_allow_list(name):
    assert name not in SAFE_FUNCTIONS


# the analytics SQL the existing tests, the query engine, the prompts and the evals use is still accepted
@pytest.mark.parametrize("sql", [
    "SELECT * FROM sales",
    "select region, sum(amount) as total from sales group by region order by 2 desc",
    "WITH t AS (SELECT sku, SUM(qty) AS q FROM sales GROUP BY sku) SELECT p.name, t.q FROM t JOIN products p ON p.sku = t.sku",
    "SELECT sku, amount, SUM(amount) OVER (PARTITION BY sku ORDER BY sale_date) AS running, "
    "RANK() OVER (ORDER BY amount DESC) AS rnk FROM sales",
    "SELECT date_trunc('month', sale_date)::date AS m, COUNT(*) FROM sales WHERE amount > 10 GROUP BY 1",
    "SELECT COUNT(*) AS n FROM sales WHERE status = 'OPEN' AND location_name LIKE 'Amazon%'",
    "SELECT max(amount) AS t, min(amount), avg(amount), count(DISTINCT sku), stddev(amount), variance(amount) FROM sales",
    "SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY amount) AS med, mode() WITHIN GROUP (ORDER BY sku) FROM sales",
    "SELECT sku, count(*) FILTER (WHERE amount > 0) AS n, string_agg(DISTINCT region, ', ') FROM sales GROUP BY sku",
    "SELECT sku, row_number() OVER (ORDER BY amount), lag(amount) OVER (ORDER BY sale_date), "
    "ntile(4) OVER (ORDER BY amount), first_value(amount) OVER (PARTITION BY sku ORDER BY sale_date) FROM sales",
    "SELECT round(amount::numeric, 2), abs(amount), ceil(amount), floor(amount), power(amount, 2), sqrt(abs(amount)), "
    "greatest(amount, 0), least(amount, 1), coalesce(amount, 0), nullif(qty, 0), amount / nullif(qty, 0) FROM sales",
    "SELECT lower(sku), upper(sku), initcap(sku), trim(sku), length(sku), substring(sku, 1, 2), left(sku, 1), "
    "right(sku, 1), replace(sku, 'a', 'b'), concat(sku, '-', region), split_part(sku, '-', 1), strpos(sku, 'a'), "
    "regexp_replace(sku, '[^0-9]', '', 'g'), lpad(sku, 5, '0'), sku || region FROM sales",
    "SELECT extract(year FROM sale_date), date_part('month', sale_date), to_char(sale_date, 'YYYY-MM'), "
    "age(current_date, sale_date), sale_date + INTERVAL '1 month', make_date(2026, 4, 1), now(), current_date, "
    "current_timestamp, to_date('2026-04-01', 'YYYY-MM-DD') FROM sales",
    "SELECT CASE WHEN amount > 100 THEN 'big' ELSE 'small' END AS size, CAST(qty AS INTEGER), "
    "EXISTS (SELECT 1 FROM products p WHERE p.sku = s.sku) FROM sales s",
    "SELECT width_bucket(amount, 0, 1000, 10) AS b, count(*) FROM sales GROUP BY 1",
    "SELECT sku FROM sales WHERE sku IN (SELECT sku FROM products) AND sale_date BETWEEN '2026-01-01' AND '2026-03-31'",
])
def test_normal_analytics_sql_is_still_accepted(sql):
    out = validate_select(sql, SCHEMA, ALLOWED)
    assert out.upper().startswith(("SELECT", "WITH"))


# ----------------------------------------------------------------------------------------------- S1: query tables

class _Spy:
    """Wraps the read-only engine and counts the connections taken from it."""

    def __init__(self, engine):
        self.engine, self.connects = engine, 0

    def connect(self):
        self.connects += 1
        return self.engine.connect()


def test_query_table_reads_go_through_the_read_only_path(client, workspace, monkeypatch):
    ws = workspace["id"]
    upload_csv(client, ws, "sales.csv", "region,qty\nNorth,2\nSouth,3\nSouth,5\n", name="Sales")
    spy = _Spy(get_engine())
    monkeypatch.setattr(dsvc, "get_readonly_engine", lambda: spy)

    r = client.post(api(ws, "/query-tables"), json={"name": "Region qty",
                                                     "sql": "SELECT region, SUM(qty) AS total FROM sales GROUP BY region"})
    assert r.status_code == 201, r.text
    qt = r.json()
    assert spy.connects == 2                       # the probe, then the row count after the commit
    assert qt["row_count"] == 2

    rows = client.get(api(ws, f"/datasets/{qt['id']}/rows")).json()
    assert rows["total"] == 2 and spy.connects == 3
    prof = client.get(api(ws, f"/datasets/{qt['id']}/profile"))
    assert prof.status_code == 200, prof.text
    assert spy.connects == 4

    # the view runs with the reader's rights, not the owner's
    with get_engine().connect() as c:
        if c.dialect.server_version_info >= (15,):
            opts = c.execute(text("SELECT c.reloptions FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                                  "WHERE n.nspname = :s AND c.relname = :v"),
                             {"s": _schema(ws), "v": qt["slug"]}).scalar()
            assert opts and "security_invoker=true" in opts


def _schema(ws_id: int) -> str:
    with SessionLocal(bind=get_engine()) as db:
        return db.get(m.Workspace, ws_id).schema_name


def test_the_read_only_connection_refuses_writes(client, workspace):
    with pytest.raises(Exception) as ei:
        with dsvc.readonly_connection(_schema(workspace["id"])) as conn:
            conn.execute(text("CREATE TABLE s1_should_not_exist (a int)"))
    assert "read-only" in str(ei.value)
    with dsvc.readonly_connection(_schema(workspace["id"])) as conn:
        assert conn.execute(text("SHOW transaction_read_only")).scalar() == "on"


def test_a_query_table_cannot_smuggle_sql_in_a_string(client, workspace):
    ws = workspace["id"]
    upload_csv(client, ws, "sales.csv", "region,qty\nNorth,2\n", name="Sales")
    for sql in (f"SELECT ts_stat('{STEAL}') AS w FROM sales", f"SELECT \"ts_stat\"('{STEAL}') AS w FROM sales",
                f"SELECT ts_rewrite('a'::tsquery, '{STEAL}') AS w FROM sales",
                f"SELECT query_to_xml('{STEAL}', true, true, '') AS w FROM sales"):
        r = client.post(api(ws, "/query-tables"), json={"name": "x", "sql": sql})
        assert r.status_code == 400 and "not allowed" in r.text, sql
    r = client.post(api(ws, "/sql"), json={"sql": f"SELECT ts_stat('{STEAL}')"})
    assert r.status_code == 400 and "not allowed" in r.text


# ----------------------------------------------------------------------------------------------- S3: workspaces

def test_only_platform_admins_create_workspaces_in_google_mode(client, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "auth_mode", "google")
    with SessionLocal(bind=get_engine()) as db:
        for email, admin in (("s3-staff@ellementry.test", False), ("s3-boss@ellementry.test", True)):
            u = db.get(m.User, email) or m.User(email=email, name="")
            u.is_platform_admin, u.active = admin, True
            db.add(u)
        db.commit()
        assert not dsvc.may_create_workspace(db, "s3-staff@ellementry.test")
        assert not dsvc.may_create_workspace(db, "s3-nobody@ellementry.test")
        assert dsvc.may_create_workspace(db, "s3-boss@ellementry.test")
        from fastapi import HTTPException

        before = db.query(m.Workspace).count()
        with pytest.raises(HTTPException) as ei:
            dsvc.create_workspace(db, "staff's own", "", "s3-staff@ellementry.test")
        assert ei.value.status_code == 403
        db.rollback()
        assert db.query(m.Workspace).count() == before


def test_google_mode_create_workspace_route_refuses_non_admins(client, google, monkeypatch):
    """Through the HTTP route, signed in with a (simulated) Google account."""
    monkeypatch.setattr(get_settings(), "bootstrap_admins", f"s3boss@{DOMAIN}")
    staff, _ = sign_in(google, email=f"s3staff@{DOMAIN}")
    r = staff.post("/api/workspaces", json={"name": "s3-staff-space"})
    assert r.status_code == 403 and "platform administrators" in r.text
    boss, _ = sign_in(google, email=f"s3boss@{DOMAIN}")
    r = boss.post("/api/workspaces", json={"name": "s3-boss-space"})
    assert r.status_code == 201, r.text
    boss.delete(f"/api/workspaces/{r.json()['id']}")


def test_dev_mode_keeps_workspace_creation_open(client):
    assert get_settings().auth_mode == "dev"
    r = client.post("/api/workspaces", headers={"X-User-Email": "someone-else@local"}, json={"name": "s3-dev"})
    assert r.status_code == 201, r.text
    client.delete(f"/api/workspaces/{r.json()['id']}", headers={"X-User-Email": "someone-else@local"})

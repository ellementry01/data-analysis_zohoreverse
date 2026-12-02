"""Regression tests for the fixes from the 2 Dec 2026 code review (docs/CODE_REVIEW_2026-12-02.md).
Today is pinned to 2026-10-17; the mini model is described in test_query_engine.py."""
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import text

from conftest import api, build_mini, upload_csv

AMOUNT = {"field": "sales.amount", "agg": "sum"}


@pytest.fixture(scope="module")
def mini(client):
    m = build_mini(client, "rev")
    yield m
    client.delete(f"/api/workspaces/{m['ws']}")


def run(client, mini, spec: dict, status: int = 200) -> dict:
    r = client.post(api(mini["ws"], "/query"), json=spec)
    assert r.status_code == status, r.text
    return r.json()


def table(res: dict) -> dict:
    cols = res["columns"]
    di = [i for i, c in enumerate(cols) if c["role"] == "dimension"]
    mi = [i for i, c in enumerate(cols) if c["role"] == "measure"]
    out = {}
    for r in res["rows"]:
        k = tuple(r[i] for i in di)
        v = tuple(r[i] for i in mi)
        out[k[0] if len(k) == 1 else k] = v[0] if len(v) == 1 else v
    return out


# ----------------------------------------------------------------------------------------------- A1 business day in IST

def test_today_is_the_india_business_day(monkeypatch):
    from app import config

    s = config.get_settings()
    monkeypatch.setattr(s, "today_override", None)
    assert config.today() == datetime.now(ZoneInfo("Asia/Kolkata")).date()
    monkeypatch.setattr(s, "app_timezone", "Not/AZone")   # no such zone: the fixed IST offset is used
    assert config.today() == datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
    monkeypatch.setattr(s, "today_override", "2026-10-17")
    assert config.today() == date(2026, 10, 17)


# ----------------------------------------------------------------------------------------------- A2 last N days

def test_last_n_days_is_n_days_like_the_preset():
    from app.services.filters import resolve_date_range

    t = date(2026, 10, 17)
    assert resolve_date_range({"last": 7, "unit": "days"}, t) == resolve_date_range("last_7_days", t)
    lo, hi = resolve_date_range({"last": 30, "unit": "days"}, t)
    assert (hi - lo).days == 30


# ----------------------------------------------------------------------------------------------- A3 row cap

def test_row_cap_keeps_the_newest_periods_and_reports_truncated(client, mini, monkeypatch):
    spec = {"dimensions": [{"field": "sales.sale_date", "grain": "month"}], "measures": [AMOUNT]}
    res = run(client, mini, spec)
    assert [r[0] for r in res["rows"]] == ["2026-07-01", "2026-08-01", "2026-09-01", "2026-10-01"]
    assert res["truncated"] is False
    monkeypatch.setattr("app.services.query_engine.DEFAULT_LIMIT", 2)
    res = run(client, mini, spec)
    assert res["rows"] == [["2026-09-01", 1110.0], ["2026-10-01", 30.0]]   # newest two, still ascending
    assert res["truncated"] is True
    # a user's own limit is not "truncated" and keeps its plain ascending order
    res = run(client, mini, {**spec, "limit": 2})
    assert [r[0] for r in res["rows"]] == ["2026-07-01", "2026-08-01"] and res["truncated"] is False
    # non-time listings report the cap too
    res = run(client, mini, {"dimensions": [{"field": "sales.sku"}], "measures": [AMOUNT]})
    assert res["row_count"] == 2 and res["truncated"] is True


# ----------------------------------------------------------------------------------------------- A4 comparison buckets

def test_compare_weekly_buckets_match_after_the_shift(client, mini):
    # 2-30 Sep (29 days) vs 4 Aug-1 Sep: previous weeks shifted by 29 days land mid-week and are put back on Monday
    res = run(client, mini, {"dimensions": [{"field": "sales.sale_date", "grain": "week"}], "measures": [AMOUNT],
                             "time_range": {"from": "2026-09-02", "to": "2026-09-30"}, "compare": "previous_period"})
    t = table(res)
    assert t["2026-08-31"][:2] == (400.0, 100.0)
    assert t["2026-09-14"][:2] == (150.0, 450.0)
    assert t["2026-09-28"][:2] == (560.0, None)
    assert t["2026-08-31"][2] == 3.0


def test_compare_monthly_buckets_for_a_part_month_range(client, mini):
    # 1 Sep-17 Oct vs 16 Jul-31 Aug (a day-count shift, like FY to date): August's bucket lands on 1 Sep
    res = run(client, mini, {"dimensions": [{"field": "@time", "grain": "month"}], "measures": [AMOUNT],
                             "time_range": {"from": "2026-09-01", "to": "2026-10-17"}, "compare": "previous_period"})
    t = table(res)
    assert t["2026-09-01"][:2] == (1110.0, 550.0)
    assert t["2026-10-01"][:2] == (30.0, None)


# ----------------------------------------------------------------------------------------------- A5 / A6 metrics

ORDERS = """order_id,order_date,ship_date,order_value
1,2026-09-28,2026-10-02,100
2,2026-10-03,2026-10-05,50
"""


def test_metrics_on_different_date_columns_get_their_own_range(client, mini):
    ws = mini["ws"]
    d = upload_csv(client, ws, "orders.csv", ORDERS, name="Orders")["dataset"]
    for name, col in (("ordered_value", "order_date"), ("shipped_value", "ship_date")):
        r = client.post(api(ws, "/metrics"), json={"kind": "simple", "name": name, "label": name, "dataset_id": d["id"],
                                                   "expression": "SUM(order_value)", "time_column": col})
        assert r.status_code == 201, r.text
    res = run(client, mini, {"measures": [{"metric": "ordered_value"}, {"metric": "shipped_value"}], "time_range": "this_month"})
    assert res["rows"][0] == [50.0, 150.0]
    res = run(client, mini, {"dimensions": [{"field": "@time", "grain": "month"}],
                             "measures": [{"metric": "ordered_value"}, {"metric": "shipped_value"}]})
    assert table(res) == {"2026-09-01": (100.0, None), "2026-10-01": (50.0, 150.0)}


def test_composite_division_by_zero_gives_empty(client, mini):
    ws = mini["ws"]
    r = client.post(api(ws, "/metrics"), json={"kind": "simple", "name": "refund_rows", "label": "Refund rows",
                                               "dataset_id": mini["ds"]["sales"], "expression": "COUNT(sale_id)",
                                               "filters": [{"column": "txn_type", "op": "eq", "value": "Refund"}]})
    assert r.status_code == 201, r.text
    r = client.post(api(ws, "/metrics"), json={"kind": "composite", "name": "sales_per_refund", "label": "Sales per refund",
                                               "expression": "{net_sales} / {refund_rows}"})
    assert r.status_code == 201, r.text
    res = run(client, mini, {"measures": [{"metric": "sales_per_refund"}, {"metric": "refund_rows"}]})
    assert res["rows"][0] == [None, 0]
    assert "NULLIF" in res["sql"].upper()


def test_guard_division_wraps_every_divisor_once():
    from app.services.query_engine import _guard_division

    out = _guard_division('(CAST(f0."a" AS NUMERIC) / CAST(f1."b" AS NUMERIC)) * 100 / NULLIF(x, 0)')
    assert out.count("NULLIF") == 2 and 'NULLIF(CAST(f1."b" AS DECIMAL), 0)' in out
    assert _guard_division(out) == out


# ----------------------------------------------------------------------------------------------- A7 schema lock

def test_loads_take_the_workspace_schema_lock(client, workspace, monkeypatch):
    from app.db import get_engine
    from app.services import warehouse

    seen = []
    real = warehouse.lock_schema
    monkeypatch.setattr(warehouse, "lock_schema", lambda conn, schema: (seen.append(schema), real(conn, schema)))
    upload_csv(client, workspace["id"], "a.csv", "k,v\n1,2\n", name="A")
    schema = client.get(f"/api/workspaces/{workspace['id']}").json().get("schema_name") or seen[0]
    assert seen and set(seen) == {schema}
    # while one transaction holds it, another cannot take it (it waits instead of colliding)
    with get_engine().connect() as a, get_engine().connect() as b:
        with a.begin():
            real(a, schema)
            assert b.execute(text("SELECT pg_try_advisory_xact_lock(hashtext(:s))"), {"s": schema}).scalar() is False
            b.rollback()
        assert b.execute(text("SELECT pg_try_advisory_xact_lock(hashtext(:s))"), {"s": schema}).scalar() is True
        b.rollback()


# ----------------------------------------------------------------------------------------------- A8 unrelated fields

def test_unrelated_field_no_longer_borrows_a_reachable_datasets_column(client, mini):
    upload_csv(client, mini["ws"], "segments.csv", "segment,channel_type\nS1,D2C\nS2,Marketplace\n", name="Segments")
    # segments is not related to sales; channels (reachable) also has channel_type - it must not be used silently
    r = run(client, mini, {"dimensions": [{"field": "segments.channel_type"}], "measures": [AMOUNT]}, status=400)
    assert "no relationship" in r["detail"]
    # a same-named column on the fact itself is still used, with a warning saying so
    res = run(client, mini, {"dimensions": [{"field": "stock.sku"}], "measures": [AMOUNT]})
    assert table(res)["P1"] == 1200.0
    assert any("was used instead" in w for w in res["warnings"])


# ----------------------------------------------------------------------------------------------- A9 lookup uniqueness

def test_lookup_duplicates_after_a_reload_are_flagged(client, workspace):
    ws = workspace["id"]
    facts = upload_csv(client, ws, "f.csv", "code,amt\nA,10\nB,5\n", name="Facts")["dataset"]
    lk = upload_csv(client, ws, "l.csv", "code,grp\nA,G1\nB,G2\n", name="Lookup")["dataset"]
    r = client.post(api(ws, "/relationships"), json={"from_dataset_id": facts["id"], "from_column": "code",
                                                      "to_dataset_id": lk["id"], "to_column": "code"})
    assert r.status_code == 201, r.text
    spec = {"dimensions": [{"field": "lookup.grp"}], "measures": [{"field": "facts.amt", "agg": "sum"}]}

    def rel():
        return client.get(api(ws, "/relationships")).json()[0]["cardinality"]

    upload_csv(client, ws, "l.csv", "code,grp\nA,G1\nA,G3\nB,G2\n", mode="replace", dataset_id=lk["id"])
    assert rel() == "many_to_many"
    res = client.post(api(ws, "/query"), json=spec).json()
    assert any("duplicate values" in w for w in res["warnings"])
    upload_csv(client, ws, "l.csv", "code,grp\nA,G1\nB,G2\n", mode="replace", dataset_id=lk["id"])
    assert rel() == "many_to_one"
    res = client.post(api(ws, "/query"), json=spec).json()
    assert not any("duplicate values" in w for w in res["warnings"])

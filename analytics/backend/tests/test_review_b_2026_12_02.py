"""Regression tests for Batch B of the 2 Dec 2026 code review (docs/CODE_REVIEW_2026-12-02.md): B1 query tables and
hidden datasets, B2 hidden columns and business rules, B3 the connector row cap. The mini model is in conftest.py."""
import pytest
from sqlalchemy import text

from conftest import api, build_mini


def as_(who):
    return {"X-User-Email": who}


# ----------------------------------------------------------------------------------------------- B1 query tables

@pytest.fixture(scope="module")
def guarded(client):
    """Spend is restricted to cfo@b1.test; editor@b1.test and viewer@b1.test may not read it."""
    mini = build_mini(client, "revb1")
    ws = mini["ws"]
    for email, role in (("viewer@b1.test", "viewer"), ("cfo@b1.test", "viewer"), ("editor@b1.test", "editor")):
        assert client.put(api(ws, "/members"), json={"user_email": email, "role": role}).status_code in (200, 201)
    assert client.post(api(ws, "/access-rules"), json={"target_type": "dataset", "target": "spend", "principal_type": "user",
                                                       "principal": "cfo@b1.test"}).status_code == 201
    yield mini
    client.delete(api(ws, ""))


@pytest.mark.parametrize("sql", [
    "SELECT channel, spend FROM spend",
    "SELECT s.channel FROM sales s JOIN spend p ON p.channel = s.channel",
    "WITH x AS (SELECT * FROM spend) SELECT * FROM x",
    "SELECT channel FROM channels WHERE channel IN (SELECT channel FROM spend)",
])
def test_a_query_table_cannot_be_built_on_a_dataset_the_user_cannot_see(client, guarded, sql):
    r = client.post(api(guarded["ws"], "/query-tables"), json={"name": "Leak", "sql": sql}, headers=as_("editor@b1.test"))
    assert r.status_code == 400, r.text
    names = {d["name"] for d in client.get(api(guarded["ws"], "/datasets")).json()}
    assert "Leak" not in names


def test_a_query_table_on_a_hidden_dataset_is_hidden_too(client, guarded):
    ws = guarded["ws"]
    # an admin (owner@local) may build it ...
    qt = client.post(api(ws, "/query-tables"), json={"name": "Spend copy", "sql": "SELECT channel, spend FROM spend"})
    assert qt.status_code == 201, qt.text
    qt = qt.json()
    qt2 = client.post(api(ws, "/query-tables"), json={"name": "Spend copy two", "sql": "SELECT channel, spend FROM spend_copy"})
    assert qt2.status_code == 201, qt2.text
    qt2 = qt2.json()
    try:
        # ... but people who may not read spend can't read it through either query table
        for who in ("editor@b1.test", "viewer@b1.test"):
            h = as_(who)
            listed = {d["slug"] for d in client.get(api(ws, "/datasets"), headers=h).json()}
            assert not listed & {"spend", "spend_copy", "spend_copy_two"}, who
            for d in (qt, qt2):
                assert client.get(api(ws, f"/datasets/{d['id']}"), headers=h).status_code == 404, who
                assert client.get(api(ws, f"/datasets/{d['id']}/rows"), headers=h).status_code == 404, who
                assert client.get(api(ws, f"/datasets/{d['id']}/export"), headers=h).status_code == 404, who
            assert "spend_copy" not in {d["slug"] for d in client.get(api(ws, "/model"), headers=h).json()["datasets"]}
            assert client.post(api(ws, "/sql"), json={"sql": "SELECT SUM(spend) FROM spend_copy"}, headers=h).status_code == 400
            assert client.post(api(ws, "/query"), json={"measures": [{"field": "spend_copy.spend", "agg": "sum"}]},
                               headers=h).status_code == 400
        e = as_("editor@b1.test")
        assert client.put(api(ws, f"/query-tables/{qt['id']}"), json={"name": "Spend copy", "sql": "SELECT channel FROM channels"},
                          headers=e).status_code == 404
        assert client.post(api(ws, "/query-tables"), json={"name": "Via copy", "sql": "SELECT * FROM spend_copy"},
                           headers=e).status_code == 400
        # the person the rule names still reads it
        c = as_("cfo@b1.test")
        r = client.get(api(ws, f"/datasets/{qt2['id']}/rows"), headers=c)
        assert r.status_code == 200 and r.json()["total"] == 3
    finally:
        assert client.delete(api(ws, f"/datasets/{qt2['id']}")).status_code == 204
        assert client.delete(api(ws, f"/datasets/{qt['id']}")).status_code == 204


def test_query_tables_on_visible_datasets_still_work_for_editors(client, guarded):
    ws = guarded["ws"]
    e = as_("editor@b1.test")
    r = client.post(api(ws, "/query-tables"), json={"name": "Sales by channel",
                                                   "sql": "SELECT channel, SUM(amount) AS amount FROM sales GROUP BY channel"}, headers=e)
    assert r.status_code == 201, r.text
    qt = r.json()
    try:
        assert client.get(api(ws, f"/datasets/{qt['id']}/rows"), headers=as_("viewer@b1.test")).status_code == 200
    finally:
        assert client.delete(api(ws, f"/datasets/{qt['id']}")).status_code == 204


# ----------------------------------------------------------------------------------------------- B2 hidden columns

@pytest.fixture(scope="module")
def mini_b2(client):
    m = build_mini(client, "revb2")
    yield m
    client.delete(api(m["ws"], ""))


def _value(client, ws, spec):
    r = client.post(api(ws, "/query"), json=spec)
    assert r.status_code == 200, r.text
    return r.json()["rows"][0][0], r.json().get("warnings", [])


def test_hiding_a_column_keeps_rules_and_metric_filters_that_use_it(client, mini_b2):
    ws, sales = mini_b2["ws"], mini_b2["ds"]["sales"]
    rule = client.post(api(ws, "/rules"), json={"dataset_id": sales, "name": "No transfers",
                                                "filters": [{"column": "txn_type", "op": "neq", "value": "Transfer"}]})
    assert rule.status_code == 201, rule.text
    amount = {"measures": [{"field": "sales.amount", "agg": "sum"}]}
    net = {"measures": [{"metric": "net_sales"}]}
    try:
        assert _value(client, ws, amount)[0] == 1390.0        # 1890 less the 500 transfer
        assert _value(client, ws, net)[0] == 1390.0
        r = client.patch(api(ws, f"/datasets/{sales}/columns/txn_type"), json={"hidden": True})
        assert r.status_code == 200, r.text
        # hidden from display and selection ...
        model = client.get(api(ws, "/model")).json()
        fields = next(d for d in model["datasets"] if d["slug"] == "sales")["fields"]
        assert "txn_type" not in {f["name"] for f in fields}
        r = client.post(api(ws, "/query"), json={"dimensions": [{"field": "sales.txn_type"}], "measures": amount["measures"]})
        assert r.status_code == 400
        # ... but the rule and the metric's filter still apply
        assert _value(client, ws, amount)[0] == 1390.0
        assert _value(client, ws, net)[0] == 1390.0
    finally:
        client.patch(api(ws, f"/datasets/{sales}/columns/txn_type"), json={"hidden": False})
        client.delete(api(ws, f"/rules/{rule.json()['id']}"))


def test_hiding_a_metric_date_column_keeps_its_dates(client, mini_b2):
    ws, stock = mini_b2["ws"], mini_b2["ds"]["stock"]
    spec = {"measures": [{"metric": "stock_on_hand"}]}
    before = _value(client, ws, spec)[0]
    assert before == 20.0                                     # the latest snapshot, 2026-09-30: 15 + 5
    assert client.patch(api(ws, f"/datasets/{stock}/columns/snapshot_date"), json={"hidden": True}).status_code == 200
    try:
        assert _value(client, ws, spec)[0] == before
    finally:
        client.patch(api(ws, f"/datasets/{stock}/columns/snapshot_date"), json={"hidden": False})


# ----------------------------------------------------------------------------------------------- B3 connector row cap

SRC = "conn_src_review_b3"


@pytest.fixture()
def big_source(client):
    from app.db import get_engine

    eng = get_engine()
    with eng.begin() as c:
        c.execute(text(f"DROP SCHEMA IF EXISTS {SRC} CASCADE"))
        c.execute(text(f"CREATE SCHEMA {SRC}"))
        c.execute(text(f"CREATE TABLE {SRC}.items (id int PRIMARY KEY, name text)"))
        c.execute(text(f"INSERT INTO {SRC}.items VALUES (1, 'Kadai'), (2, 'Tawa'), (3, 'Jug')"))
    yield SRC
    with eng.begin() as c:
        c.execute(text(f"DROP SCHEMA IF EXISTS {SRC} CASCADE"))


def test_the_connector_row_cap_is_reported(client, workspace, big_source, monkeypatch, caplog):
    from app import models as m
    from app.db import SessionLocal
    from app.services import connectors
    from app.services.connectors import sync_dataset

    ws = workspace["id"]
    cfg = {"host": "localhost", "port": 5432, "database": "ellementry_analytics_test", "user": "dw_owner", "schema": big_source}
    cid = client.post(api(ws, "/connectors"), json={"name": "Local PG", "kind": "postgresql", "config": cfg}).json()["id"]

    # under the cap: no warning
    ds = client.post(api(ws, f"/connectors/{cid}/import"), json={"tables": [{"schema": big_source, "table": "items"}]}).json()[0]
    assert "warning" not in ds and ds["row_count"] == 3
    with SessionLocal() as db:
        res = sync_dataset(db, db.get(m.Workspace, ws), db.get(m.Dataset, ds["id"]))
        assert res["truncated"] is False and "warning" not in res

    # over the cap: the rows are still cut, but it is logged and reported
    monkeypatch.setattr(connectors, "MAX_IMPORT_ROWS", 2)
    caplog.set_level("WARNING", logger="app.services.connectors")
    r = client.post(api(ws, f"/datasets/{ds['id']}/sync"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["rows"] == 2 and body["truncated"] is True and "2" in body["warning"]
    assert body["dataset"]["row_count"] == 2 and body["dataset"]["source_info"]["truncated_at"] == 2
    assert any("more than" in rec.getMessage() for rec in caplog.records)
    with SessionLocal() as db:   # an unchanged scheduled re-sync still says so
        res = sync_dataset(db, db.get(m.Workspace, ws), db.get(m.Dataset, ds["id"]), force=False)
        assert res["unchanged"] is True and res["truncated"] is True

    imp = client.post(api(ws, f"/connectors/{cid}/import"), json={"tables": [{"schema": big_source, "table": "items", "name": "Items 2"}]})
    assert imp.status_code == 201 and "2" in imp.json()[0]["warning"]
    # a preview asks for its own small limit and is not a cut table
    prev = client.get(api(ws, f"/connectors/{cid}/preview"), params={"table": "items", "schema": big_source})
    assert prev.status_code == 200 and len(prev.json()["rows"]) == 2

    # the schedule's status says so too
    from app.services import scheduler

    with SessionLocal() as db:
        db.add(m.RefreshSchedule(workspace_id=ws, dataset_id=ds["id"], interval_minutes=60, enabled=True))
        db.commit()
    with SessionLocal() as db:   # other workspaces' schedules are left alone while this runs
        others = db.query(m.RefreshSchedule).filter(m.RefreshSchedule.workspace_id != ws, m.RefreshSchedule.enabled.is_(True)).all()
        for s in others:
            s.enabled = False
        db.commit()
        ids = [s.id for s in others]
    try:
        scheduler.run_due_schedules()
    finally:
        with SessionLocal() as db:
            for i in ids:
                db.get(m.RefreshSchedule, i).enabled = True
            db.commit()
    with SessionLocal() as db:
        s = db.query(m.RefreshSchedule).filter_by(dataset_id=ds["id"]).one()
        assert s.last_status.startswith("ok: 2 rows") and "cut" in s.last_status

    # back under the cap: the mark goes away
    monkeypatch.setattr(connectors, "MAX_IMPORT_ROWS", 2_000_000)
    body = client.post(api(ws, f"/datasets/{ds['id']}/sync")).json()
    assert body["truncated"] is False and "truncated_at" not in body["dataset"]["source_info"]

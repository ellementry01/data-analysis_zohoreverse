"""Regression tests for Batch C of the 2 Dec 2026 code review (docs/CODE_REVIEW_2026-12-02.md): the row cap of the SQL
console and of exports (reported, not silent), and integer columns that stay integer past the first 2,000 rows."""
import io

import pandas as pd
import pytest

from conftest import api, upload_csv

from app.config import get_settings
from app.services.typeinfer import coerce, infer_type

ROWS = "sku,amount\n" + "".join(f"s{i:02d},{i}\n" for i in range(10))


@pytest.fixture()
def small_caps(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "query_row_limit", 3)
    monkeypatch.setattr(s, "export_row_limit", 4)
    return s


# ----------------------------------------------------------------------------------------------- row caps

def test_sql_console_puts_the_cap_in_the_sql_and_reports_it(client, workspace, small_caps):
    ws = workspace["id"]
    upload_csv(client, ws, "s.csv", ROWS, name="Sales")
    r = client.post(api(ws, "/sql"), json={"sql": "SELECT sku, amount FROM sales ORDER BY sku"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["rows"] == [["s00", 0], ["s01", 1], ["s02", 2]]
    assert body["truncated"] is True and body["row_count"] == 3
    assert "LIMIT 4" in body["sql"]          # the database stops at cap + 1, it does not send the whole table
    # within the cap: every row, not truncated
    r = client.post(api(ws, "/sql"), json={"sql": "SELECT sku FROM sales WHERE amount < 3"})
    assert r.status_code == 200 and r.json()["truncated"] is False and r.json()["row_count"] == 3


def test_sql_console_cap_still_rejects_unsafe_sql(client, workspace, small_caps):
    ws = workspace["id"]
    upload_csv(client, ws, "s.csv", ROWS, name="Sales")
    for sql in ("DELETE FROM sales", "SELECT * FROM _raw_sales", "SELECT 1; SELECT 2"):
        assert client.post(api(ws, "/sql"), json={"sql": sql}).status_code == 400, sql


def test_dataset_export_is_capped_and_says_so(client, workspace, small_caps):
    from openpyxl import load_workbook

    ws = workspace["id"]
    ds = upload_csv(client, ws, "s.csv", ROWS, name="Sales")["dataset"]
    r = client.get(api(ws, f"/datasets/{ds['id']}/export"), params={"format": "csv"})
    assert r.status_code == 200
    assert r.headers["x-truncated"] == "true" and r.headers["x-row-limit"] == "4"
    lines = r.content.decode("utf-8-sig").splitlines()
    assert len(lines) == 1 + 4                # header + the cap; no extra text line in the data
    r = client.get(api(ws, f"/datasets/{ds['id']}/export"), params={"format": "xlsx"})
    assert r.status_code == 200 and r.headers["x-truncated"] == "true"
    assert len(list(load_workbook(io.BytesIO(r.content)).active.iter_rows(values_only=True))) == 1 + 4


def test_dataset_export_under_the_cap_is_whole_and_unmarked(client, workspace, monkeypatch):
    monkeypatch.setattr(get_settings(), "export_row_limit", 10)
    ws = workspace["id"]
    ds = upload_csv(client, ws, "s.csv", ROWS, name="Sales")["dataset"]
    r = client.get(api(ws, f"/datasets/{ds['id']}/export"), params={"format": "csv"})
    assert r.status_code == 200 and "x-truncated" not in r.headers
    assert len(r.content.decode("utf-8-sig").splitlines()) == 11


def test_export_cap_is_larger_than_the_screen_cap_by_default():
    s = get_settings()
    assert s.export_row_limit > s.query_row_limit
    assert s.export_row_limit < 1_048_576     # one Excel sheet


def test_report_export_reports_the_query_cap(client, workspace, small_caps):
    ws = workspace["id"]
    upload_csv(client, ws, "s.csv", ROWS, name="Sales")
    spec = {"dimensions": [{"field": "sales.sku"}], "measures": [{"field": "sales.amount", "agg": "sum"}]}
    r = client.post(api(ws, "/query/export"), params={"format": "csv"}, json=spec)
    assert r.status_code == 200, r.text
    assert r.headers["x-truncated"] == "true" and r.headers["x-row-limit"] == "3"
    assert len(r.content.decode("utf-8-sig").splitlines()) == 1 + 3
    # a top-N within the cap is the user's own choice, not a cut
    r = client.post(api(ws, "/query/export"), params={"format": "csv"}, json={**spec, "limit": 2})
    assert r.status_code == 200 and "x-truncated" not in r.headers


# ----------------------------------------------------------------------------------------------- integers past row 2,000

def test_a_decimal_after_row_2000_makes_the_column_decimal():
    s = pd.Series(["1"] * 2000 + ["2.5", "3"])
    assert infer_type(s, "qty") == ("decimal", 0)
    s = pd.Series(["1"] * 2000 + ["50%"])
    assert infer_type(s, "qty")[0] == "decimal"
    assert infer_type(pd.Series(["1"] * 2500 + [None, "7"]), "qty") == ("integer", 0)


def test_an_integer_column_is_never_float():
    out, failed, bad = coerce(pd.Series(["1"] * 2000 + ["2.5", None, "3"], dtype="object"), "integer")
    assert str(out.dtype) == "Int64"
    assert out.iloc[-1] == 3 and pd.isna(out.iloc[-3]) and pd.isna(out.iloc[-2])
    assert failed == 1 and bad == ["2.5"]     # the fraction is reported, not silently rounded
    out, failed, _ = coerce(pd.Series([1.0] * 2001 + [float("nan"), 4.0]), "integer")
    assert str(out.dtype) == "Int64" and failed == 0 and out.iloc[-1] == 4


def test_upload_keeps_integers_integer_past_row_2000(client, workspace):
    ws = workspace["id"]
    lines = ["n,qty,price"] + [f"{i},{i % 7 if i % 5 else ''},{10}" for i in range(2400)]
    lines += ["2400,3,10.75"]                 # a decimal only after row 2,000
    res = upload_csv(client, ws, "big.csv", "\n".join(lines) + "\n", name="Big")
    types = {c["name"]: c["data_type"] for c in res["dataset"]["columns"]}
    assert types["n"] == "integer" and types["qty"] == "integer" and types["price"] == "decimal"
    r = client.post(api(ws, "/sql"), json={"sql": "SELECT n, qty, price FROM big WHERE n IN (2399, 2400) ORDER BY n"})
    assert r.status_code == 200, r.text
    rows = r.json()["rows"]
    assert rows[0][1] == 2399 % 7 and isinstance(rows[0][1], int)
    assert rows[1][1] == 3 and isinstance(rows[1][1], int)
    assert rows[1][2] == 10.75

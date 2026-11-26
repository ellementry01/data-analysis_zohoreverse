"""
Reorder inputs (schema 2.19): the reorder-sheet normaliser, and the rules of the mart.v_reorder_* views.

The view tests need DW_TRANSFORM_DB: a disposable, loaded and built database with migrations 260 and 270 applied and a
reorder sheet loaded, e.g.

    DW_DATABASE=<copy> python dw.py pytest -q tests/test_stock_availability.py
"""
import csv
import os

import psycopg
import pytest

from loader import normalise_planning_master as npm

# ----------------------------------------------------------------------------- normaliser

HEAD = ["SKU", "PRODNAME", "Discontinued product list", "top 40 sku", "GRADE ", "Amazon NOW  SKU", "OTHER PLATEFORM SKU",
        "Launch Date", "New sku Replacement", "New Mrp", "FACTORY NAME ", "MOQ", "MLT", "instamrart ", "Po Delivery Date ",
        "PO PENDING ", "W.H INVENTORY", "factory cost with freight", "MRP"]


def _row(sku="PWDEA3709", launch="03-05-2025", mlt="45", moq="200", po_date="", cost="76.2"):
    return [sku, "Puro 3\" Pillar Candle", "121 SKU", "", "C", "", "", launch, "MWTEA5263", "450", "ASTERBLUME ", moq, mlt,
            "yes", po_date, "0", "5160", cost, "450"]


def _sheet(path, rows, title="SKU MASTER 485", head=None):
    lines = [[title] + [""] * (len(HEAD) - 1), head or HEAD] + rows
    text = "\r\n".join("\t".join(r) for r in lines) + "\r\n"
    path.write_bytes(text.encode("utf-8"))      # bytes, as Excel saves it (write_text would double the line ends on Windows)
    return path


def test_sheet_keeps_only_planning_columns_and_fixes_dates(tmp_path):
    rows, st = npm.normalise(_sheet(tmp_path / "s.xls", [_row(), _row(sku="X2", launch="00-01-1900", mlt="NOT", po_date="30-09-2026"), [""] * 5]))
    assert st == {"rows": 2, "skipped_without_sku": 0}
    i = npm.HEADERS.index
    assert rows[0][i("Launch Date")] == "2025-05-03" and rows[0][i("Factory")] == "ASTERBLUME" and rows[0][i("MOQ")] == "200"
    assert rows[1][i("Launch Date")] == "" and rows[1][i("MLT Days")] == "NOT" and rows[1][i("PO Delivery Date")] == "2026-09-30"
    assert "MRP" not in npm.HEADERS and not any("76.2" in v for r in rows for v in r)        # prices and costs are dropped


def test_sheet_is_refused_when_it_is_not_the_reorder_sheet_or_a_product_repeats(tmp_path):
    with pytest.raises(npm.LayoutError, match="not the reorder sheet"):
        npm.normalise(_sheet(tmp_path / "a.xls", [_row()], title="Something else"))
    with pytest.raises(npm.LayoutError, match="'MLT' not found"):
        npm.normalise(_sheet(tmp_path / "b.xls", [_row()], head=[h if h != "MLT" else "Lead" for h in HEAD]))
    with pytest.raises(npm.LayoutError, match="appears twice"):
        npm.normalise(_sheet(tmp_path / "c.xls", [_row(), _row(sku="pwdea3709")]))
    with pytest.raises(npm.LayoutError, match="is not like 03-05-2025"):
        npm.normalise(_sheet(tmp_path / "d.xls", [_row(launch="May 2025")]))
    (tmp_path / "e.xls").write_bytes(b"\xd0\xcf\x11\xe0" + b"\0" * 20)
    with pytest.raises(npm.LayoutError, match="Tab delimited"):
        npm.normalise(tmp_path / "e.xls")


def test_sheet_command_writes_the_csv_and_the_log(tmp_path):
    _sheet(tmp_path / "s.xls", [_row()])
    out, log = tmp_path / "o" / "x.csv", tmp_path / "LOG.tsv"
    assert npm.main([str(tmp_path / "s.xls"), str(out), "--log", str(log)]) == 0
    got = list(csv.reader(open(out, encoding="utf-8")))
    assert got[0] == npm.HEADERS and len(got) == 2 and "SKU_PLANNING_MASTER" in log.read_text(encoding="utf-8")



# ----------------------------------------------------------------------------- the views

DB = os.environ.get("DW_TRANSFORM_DB")
needs_db = pytest.mark.skipif(not DB, reason="set DW_TRANSFORM_DB to a loaded, disposable database")


def q(sql, *a):
    with psycopg.connect(dbname=DB) as c:
        return c.execute(sql, a).fetchall()


@needs_db
def test_inputs_have_one_row_per_product_and_only_continued_ones_can_be_ordered():
    (n, distinct), = q("SELECT count(*), count(DISTINCT sku_code) FROM mart.v_reorder_inputs")
    assert n == distinct
    (cont,), = q("SELECT count(*) FROM core.dim_product WHERE lifecycle_status = 'CONTINUED' AND item_type = 'TRADING' AND NOT is_unknown_member")
    assert (q("SELECT count(*) FROM mart.v_reorder_inputs WHERE lifecycle_status = 'CONTINUED'"))[0][0] == cont
    assert not q("SELECT 1 FROM mart.v_reorder_inputs WHERE can_be_ordered AND (lifecycle_status <> 'CONTINUED' OR is_on_hold)")
    assert not q("SELECT 1 FROM mart.v_reorder_inputs WHERE grade IS NOT NULL AND grade NOT IN ('A', 'B', 'C')")


@needs_db
def test_stock_and_open_orders_match_the_stock_and_purchase_order_views():
    assert q("""SELECT 1 FROM mart.v_reorder_inputs i WHERE i.warehouse_qty <> coalesce((SELECT sum(on_hand_qty) FROM mart.v_stock_position_latest s
        WHERE s.sku_code = i.sku_code AND s.location_code = (SELECT setting_value FROM meta.pipeline_setting WHERE setting_key = 'goods_receipt_location')), 0)
        OR i.open_po_qty <> coalesce((SELECT sum(pending_qty) FROM mart.v_open_purchase_orders o WHERE o.sku_code = i.sku_code), 0)""") == []
    assert not q("SELECT 1 FROM mart.v_reorder_inputs WHERE store_qty <> 0 OR blocked_qty <> 0 OR stock_under_grn_qty <> 0")


@needs_db
def test_monthly_sales_are_net_of_returns_and_leave_out_the_excluded_channels():
    assert not q("SELECT 1 FROM mart.v_reorder_sales_monthly WHERE net_units <> units_sold - units_returned")
    (excluded,), = q("SELECT setting_value FROM meta.pipeline_setting WHERE setting_key = 'reorder.excluded_channels'")
    codes = [c.strip() for c in excluded.split(",")]
    (expect,), = q("""SELECT coalesce(sum(units_sold - units_returned), 0) FROM mart.v_net_sales_daily
        WHERE item_type = 'TRADING' AND sku_code IS NOT NULL AND NOT (channel_code = ANY (%s))""", codes)
    (got,), = q("SELECT coalesce(sum(net_units), 0) FROM mart.v_reorder_sales_monthly")
    assert got == expect
    for c in ("FRANCHISE", "SIS", "OWN_STORE", "WEBSITE", "AMAZON_FBA"):       # stores and franchise count (owner, 18 Nov 2026)
        assert c not in codes
    assert q("SELECT count(*) FROM mart.v_reorder_sales_monthly WHERE NOT is_complete_month AND month_start_date > data_through")[0][0] == 0


@needs_db
def test_data_quality_lists_each_gap_for_orderable_products_and_the_excluded_ones():
    assert not q("""SELECT 1 FROM mart.v_reorder_data_quality d JOIN mart.v_reorder_inputs i USING (sku_code)
        WHERE d.issue IN ('Missing MOQ', 'Missing MLT', 'Missing or unknown grade', 'No sales in 12 months') AND NOT i.can_be_ordered""")
    (missing_moq,), = q("SELECT count(*) FROM mart.v_reorder_inputs WHERE can_be_ordered AND moq IS NULL")
    assert q("SELECT count(*) FROM mart.v_reorder_data_quality WHERE issue = 'Missing MOQ'")[0][0] == missing_moq
    (excluded,), = q("SELECT count(*) FROM mart.v_reorder_inputs WHERE NOT can_be_ordered")
    assert q("SELECT count(*) FROM mart.v_reorder_data_quality WHERE issue = 'Excluded from ordering'")[0][0] == excluded

"""loader.normalise_product_range: the owner's product range master -> the PRODUCT_RANGE CSV (schema 2.25)."""
import csv
import json
from pathlib import Path

import pytest
from openpyxl import Workbook

from loader import normalise_product_range as npr

HEADER = ["L", "Image", "SKU number", "Description", "Components details", "Category", "Status", "Net Sale Qty",
          "Net Sale Value", "WB Top SKU ", "MP Top SKU ", "QC Top SKU", "Furniture Status", "WH Stock", "Pending order", "Status",
          "Status", "Supplier Name", "Cost", "MRP", "MOQ", "MRT"]


def _row(sku="WDKEA2695", decision="Keep", status="Regular", season=None):
    return ["Carry forward", "#VALUE!", sku, "Boxy  Wooden Wall Shelf ", None, "Kitchenware", status, 1210, 2908890.5, None, sku,
            None, None, 146, 519, decision, season, "Smart Art", 913, 2790.0, None, None]


def _book(path: Path, rows, header=HEADER):
    wb = Workbook()
    ws = wb.active
    ws.title = "New Mastor Recomendation"
    ws.append([None, None, 658, None, None, None, None, "Nov25-Oct26"])      # the totals row above the header
    ws.append(header)
    for r in rows:
        ws.append(r)
    wb.save(path)
    return path


def test_keeps_one_row_per_sku_and_tells_the_status_columns_apart(tmp_path):
    rows, st = npr.normalise(_book(tmp_path / "m.xlsx", [_row(), _row("GSTEA1905", "remove", "BFPD", "Seasonal")]))
    got = [dict(zip(npr.HEADERS, r)) for r in rows]
    assert st == {"rows": 2, "keep": 1, "remove": 1, "skipped_without_sku": 0}
    assert got[0]["SKU"] == "WDKEA2695" and got[0]["Decision"] == "Keep" and got[0]["Status"] == "Regular"
    assert got[1]["Decision"] == "Remove" and got[1]["Status"] == "BFPD" and got[1]["Season"] == "Seasonal"
    assert got[0]["Range"] == "Carry forward" and got[0]["Product Name"] == "Boxy Wooden Wall Shelf"
    assert got[0]["MRP"] == "2790" and got[0]["Net Sale Value"] == "2908890.5" and got[0]["Supplier"] == "Smart Art"
    assert "Image" not in npr.HEADERS


def test_a_sku_twice_is_refused(tmp_path):
    with pytest.raises(npr.LayoutError, match="appears twice"):
        npr.normalise(_book(tmp_path / "m.xlsx", [_row(), _row()]))


def test_a_decision_other_than_keep_or_remove_is_refused(tmp_path):
    with pytest.raises(npr.LayoutError, match="not Keep or Remove"):
        npr.normalise(_book(tmp_path / "m.xlsx", [_row(decision="")]))


def test_a_missing_decision_column_is_refused(tmp_path):
    header = HEADER[:15] + ["Decision?"] + HEADER[16:]
    with pytest.raises(npr.LayoutError, match="'Status' \\(occurrence 3\\) not found"):    # only two 'Status' columns left
        npr.normalise(_book(tmp_path / "m.xlsx", [_row()], header))


def test_command_writes_the_csv_the_contract_expects(tmp_path):
    out, log = tmp_path / "o" / "PRODUCT_RANGE__2026-11-19.csv", tmp_path / "LOG.tsv"
    assert npr.main([str(_book(tmp_path / "m.xlsx", [_row()])), str(out), "--log", str(log)]) == 0
    got = list(csv.reader(open(out, encoding="utf-8")))
    contract = json.loads((Path(npr.__file__).parent / "contracts" / "PRODUCT_RANGE.json").read_text(encoding="utf-8"))
    assert got[0] == npr.HEADERS == [c["header"] for c in contract["columns"]] and len(got) == 2
    assert "PRODUCT_RANGE" in log.read_text(encoding="utf-8")

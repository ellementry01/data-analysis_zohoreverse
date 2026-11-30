"""Quick-commerce portal downloads -> existing loader contracts (30 Nov 2026). Made-up rows only."""
import csv
import json

import pytest
from openpyxl import Workbook

from loader import normalise_qc_portals as N
from loader import validate as V
from loader.readers import read_workbook

LOOKUP = {("BLINKIT", "111"): {"sku_code": "ECDEA2871"}, ("INSTAMART", "222"): {"sku_code": "WDTEA0968"},
          ("BLINKIT", "999"): {"sku_code": ""}}


def _csv(path, header, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f); w.writerow(header); w.writerows(rows)
    return path


def _check(kind, records, tmp_path, as_of=None):
    p = N.write(kind, records, tmp_path / f"{kind}.xlsx")
    sheet, parsed = V.parse(read_workbook(p), V.load_contract(N.SOURCE[kind]))
    return parsed


def test_blinkit_sales_unit_mrp_key_status_and_contract(tmp_path):
    f = _csv(tmp_path / "s.csv", N.EXPECTED["blinkit-sales"],
             [["111", "Face", "7719", "Mfr", "3", "Pune", "Decor", "2026-11-02", "2.0", "4180.0"],
              ["555", "Other", "7719", "Mfr", "1", "Delhi", "Decor", "2026-11-03", "1.0", "990.0"]])
    recs, as_of, missing = N.convert("blinkit-sales", N.read_rows("blinkit-sales", f), LOOKUP)
    assert recs[0]["MRP (Rs)"] == 2090 and recs[0]["Quantity"] == 2          # file's mrp is the line total
    assert recs[0]["Order Id"] == "PB|2026-11-02|3|111" and recs[0]["Order Status"] == "DELIVERED"
    assert recs[0]["ELLE SKU"] == "ECDEA2871" and recs[1]["ELLE SKU"] is None and missing == ["555"]
    assert len(_check("blinkit-sales", recs, tmp_path).records) == 2


def test_blinkit_stock_warehouse_plus_darkstore_and_as_of(tmp_path):
    f = _csv(tmp_path / "soh.csv", N.EXPECTED["blinkit-soh"],
             [["2026-11-29", "Pune P3 - Feeder Warehouse", "4572", "111", "Face", "10", "26"],
              ["2026-11-29", "Kundli - Feeder Warehouse", "2010", "999", "Bowl", "0", "0"]])
    recs, as_of, missing = N.convert("blinkit-soh", N.read_rows("blinkit-soh", f), LOOKUP)
    assert as_of == "2026-11-29" and missing == ["999"]                       # ambiguous in the lookup: no SKU, listed
    assert (recs[0]["Warehouse"], recs[0]["Darkstore"], recs[0]["Total sellable"]) == (10, 26, 36)
    assert len(_check("blinkit-soh", recs, tmp_path).records) == 2


def test_stock_file_with_two_dates_is_refused(tmp_path):
    f = _csv(tmp_path / "soh.csv", N.EXPECTED["blinkit-soh"],
             [["2026-11-29", "A", "1", "111", "x", "1", "1"], ["2026-11-30", "A", "1", "111", "x", "1", "1"]])
    with pytest.raises(N.LayoutError):
        N.convert("blinkit-soh", N.read_rows("blinkit-soh", f), LOOKUP)


def test_unexpected_header_is_refused(tmp_path):
    f = _csv(tmp_path / "x.csv", ["item_id", "something_else"], [["1", "2"]])
    with pytest.raises(N.LayoutError):
        N.read_rows("blinkit-sales", f)


def test_instamart_stock_and_sales_get_the_sku_column(tmp_path):
    f = _csv(tmp_path / "im.csv", N.EXPECTED["instamart-soh"],
             [["Ambient", "BLR IM1", "BANGALORE", "222", "Spoon", "K", "S", "1095", "Home", "365", "0", "[]", "0", "22"]])
    recs, _, missing = N.convert("instamart-soh", N.read_rows("instamart-soh", f), LOOKUP)
    assert recs[0]["Elle SKU"] == "WDTEA0968" and recs[0]["WarehouseQtyAvailable"] == 22 and not missing
    assert len(_check("instamart-soh", recs, tmp_path).records) == 1

    import datetime as dt
    wb = Workbook(); ws = wb.active; ws.title = "Sales Report"
    ws.append([None] + N.EXPECTED["instamart-sales"])
    ws.append([0, "ellementry", dt.datetime(2026, 11, 26), "Delhi", "x", "1400547", "a", "b", "c", "Spoon", "2 pieces",
               "222", "No", None, 0, 890, 1, 890])
    wb.save(tmp_path / "bp.xlsx")
    recs, _, missing = N.convert("instamart-sales", N.read_rows("instamart-sales", tmp_path / "bp.xlsx"), LOOKUP)
    assert recs[0]["Elle SKU"] == "WDTEA0968"
    assert len(_check("instamart-sales", recs, tmp_path).records) == 1


def test_inbox_mode_writes_sidecars_inbox_sync_accepts(tmp_path, monkeypatch):
    monkeypatch.setattr(N, "read_lookup", lambda: LOOKUP)
    raw = tmp_path / "raw"; raw.mkdir()
    _csv(raw / "BLINKIT_PB_SOH__2026-11-29.csv", N.EXPECTED["blinkit-soh"],
         [["2026-11-29", "Pune P3 - Feeder Warehouse", "4572", "111", "Face", "10", "26"]])
    _csv(raw / "BLINKIT_PB_SALES__2026-11-23_2026-11-29.csv", N.EXPECTED["blinkit-sales"],
         [["111", "Face", "7719", "Mfr", "3", "Pune", "Decor", "2026-11-25", "1.0", "2090.0"]])
    assert N.main(["inbox", str(raw), str(tmp_path / "out")]) == 0
    metas = {json.loads(p.read_text())["source"]: json.loads(p.read_text()) for p in (tmp_path / "out").glob("*.meta.json")}
    assert metas["BLINKIT_INVENTORY"]["kind"] == "snapshot" and metas["BLINKIT_INVENTORY"]["as_of"] == "2026-11-29"
    assert metas["BLINKIT_SALES"]["kind"] == "period" and metas["BLINKIT_SALES"]["period_to"] == "2026-11-25"
    assert all(m["origin"] == "portals" for m in metas.values())
    from loader import inbox_sync
    done, problems = inbox_sync.process_folder(tmp_path / "exports", tmp_path / "out", dry_run=True)
    assert not problems and len(done) == 2

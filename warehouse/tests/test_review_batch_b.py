"""2 Dec 2026 code review, Batch B (B4-B7). Made-up rows only, no database."""
import csv
import hashlib
import json
import time

from loader import inbox_sync as ib
from loader import normalise_amazon_api as na
from loader import normalise_amazon_seller_returns as sr
from loader import normalise_qc_portals as N

import reconcile

LOOKUP = {("BLINKIT", "111"): {"sku_code": "ECDEA2871"}}


# ---- B4: Amazon's returns and inventory reports are not quoted; a value may start with '"'

def _tsv(path, header, rows):
    path.write_bytes(("\n".join("\t".join(r) for r in [header] + rows) + "\n").encode("utf-8"))
    return path


def test_fba_returns_item_name_starting_with_a_quote_keeps_its_columns(tmp_path):
    row = ["2026-11-03T10:00:00+00:00", "171-1", "SWSWA2580", "B0X", "X00", '"Big" 12" Tray, black', "1", "BLR4",
           "SELLABLE", "NOT_COMPATIBLE", "LPN1", ""]
    p = _tsv(tmp_path / "AMAZON_FBA_RETURNS__2026-11-01_2026-11-30.tsv", na.FBA_RETURNS, [row, row[:5] + ["Plain"] + row[6:]])
    header, rows = na.convert("AMAZON_FBA_RETURNS", p)
    assert len(rows) == 2 and rows[0][5] == '"Big" 12" Tray, black' and rows[0][6] == "1" and rows[1][5] == "Plain"


def test_mfn_returns_item_name_starting_with_a_quote_keeps_its_columns(tmp_path):
    vals = dict.fromkeys(sr.HEADERS, "")
    vals.update({"Order ID": "171-1", "Order date": "01-Nov-2026", "Return request date": "03-Nov-2026",
                 "Item Name": '"Big" tray', "Return quantity": "1"})
    p = _tsv(tmp_path / "r.tsv", sr.HEADERS, [[vals[h] for h in sr.HEADERS]])
    out, = sr.read_report(p)
    assert out[sr.HEADERS.index("Item Name")] == '"Big" tray' and out[sr.HEADERS.index("Return quantity")] == "1"


def test_the_ledger_is_quoted_and_still_reads(tmp_path):
    # Amazon's ledger report wraps every value in '"' (checked on the Dec 2026 downloads)
    vals = ["11/24/2026", "X00", "B0X", "SWSWA2580", 'Tray 12" black'] + ["SELLABLE"] + ["0"] * 13 + ["", "IN"]
    q = lambda r: ['"' + v.replace('"', '""') + '"' for v in r]
    p = _tsv(tmp_path / "AMAZON_FBA_LEDGER__2026-11-24_2026-11-30.tsv", q(na.FBA_LEDGER), [q(vals)])
    header, rows = na.convert("AMAZON_FBA_LEDGER", p)
    assert header == na.FBA_LEDGER and rows[0][0] == "2026-11-24" and rows[0][4] == 'Tray 12" black'


# ---- B5: one bad portal file does not stop the others; reruns give the same bytes

def _csv(path, header, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f); w.writerow(header); w.writerows(rows)
    return path


def test_one_bad_portal_file_does_not_stop_the_others(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(N, "read_lookup", lambda: LOOKUP)
    raw, out = tmp_path / "raw", tmp_path / "out"; raw.mkdir()
    _csv(raw / "BLINKIT_PB_SALES__2026-11-23_2026-11-29.csv", N.EXPECTED["blinkit-sales"],
         [["111", "Face", "7719", "Mfr", "3", "Pune", "Decor", "2026-11-25", "abc", "2090.0"]])   # not a number
    (raw / "INSTAMART_BP_SALES__2026-11-01_2026-11-29.xlsx").write_bytes(b"not a workbook")       # damaged
    _csv(raw / "BLINKIT_PB_SOH__2026-11-29.csv", N.EXPECTED["blinkit-soh"],
         [["2026-11-29", "Pune P3 - Feeder Warehouse", "4572", "111", "Face", "10", "26"]])
    assert N.main(["inbox", str(raw), str(out)]) == 1
    err = capsys.readouterr().err
    assert "BLINKIT_PB_SALES__2026-11-23_2026-11-29.csv: ValueError" in err
    assert "INSTAMART_BP_SALES__2026-11-01_2026-11-29.xlsx: BadZipFile" in err
    assert [p.name for p in out.glob("*.xlsx")] == ["BLINKIT_INVENTORY__2026-11-29.xlsx"]


def test_converting_the_same_portal_file_again_is_not_filed_twice(tmp_path, monkeypatch):
    monkeypatch.setattr(N, "read_lookup", lambda: LOOKUP)
    raw, out, ex = tmp_path / "raw", tmp_path / "out", tmp_path / "exports"; raw.mkdir(); ex.mkdir()
    _csv(raw / "BLINKIT_PB_SOH__2026-11-29.csv", N.EXPECTED["blinkit-soh"],
         [["2026-11-29", "Pune P3 - Feeder Warehouse", "4572", "111", "Face", "10", "26"]])
    assert N.main(["inbox", str(raw), str(out)]) == 0
    first = (out / "BLINKIT_INVENTORY__2026-11-29.xlsx").read_bytes()
    ib.process_folder(ex, out)
    time.sleep(1.1)                                     # openpyxl stamps the save time to the second
    assert N.main(["inbox", str(raw), str(out)]) == 0
    assert (out / "BLINKIT_INVENTORY__2026-11-29.xlsx").read_bytes() == first
    done, problems = ib.process_folder(ex, out)
    assert not problems and "skipped (already in the manifest)" in done[0]
    assert len(list(csv.DictReader(open(ex / "MANIFEST.tsv", encoding="utf-8"), delimiter="\t"))) == 1


# ---- B6: a warehouse check with no row (or NULL) prints DIFF instead of crashing

def test_a_check_with_no_row_is_a_diff_not_a_crash(monkeypatch, capsys):
    monkeypatch.setattr(reconcile, "sql", lambda q: [])
    assert reconcile.one("SELECT sum(x) FROM t") is None
    assert reconcile.compare("retail invoices", 12.5, None) is False
    assert reconcile.compare("retail invoices", 12.5, "12.5") is True
    out = capsys.readouterr().out
    assert out.splitlines()[0].startswith("DIFF retail invoices") and "(no value)" in out


def test_no_successful_build_is_reported_not_a_crash(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(reconcile, "sql", lambda q: [])
    assert reconcile.main(tmp_path) == 1
    assert "no successful transform run" in capsys.readouterr().out


# ---- B7: a different same-day file of the same name never replaces the copy as received

def _make(folder, name, content, **meta):
    folder.mkdir(exist_ok=True)
    (folder / name).write_bytes(content)
    m = {"source": "ERP_RETAIL_SALES", "kind": "period", "original_name": "Retail Sales.xls",
         "downloaded_at": "2026-11-19T01:40:00+00:00", "period_from": "2026-04-01", "period_to": "2026-11-18", "as_of": None,
         "sha256": hashlib.sha256(content).hexdigest()}
    m.update(meta)
    (folder / (name + ".meta.json")).write_text(json.dumps(m), encoding="utf-8")


def test_two_different_same_day_files_with_one_name_keep_both_originals(tmp_path):
    ex = tmp_path / "exports"; ex.mkdir()
    name = "ERP_RETAIL_SALES__2026-04-01_2026-11-18.xls"
    _make(tmp_path / "a", name, b"first")
    _make(tmp_path / "b", name, b"second")
    ib.process_folder(ex, tmp_path / "a")
    done, problems = ib.process_folder(ex, tmp_path / "b")
    assert not problems
    orig = ex / "_originals" / "expand_2026-11-19"
    second = orig / f"ERP_RETAIL_SALES__2026-04-01_2026-11-18__{hashlib.sha256(b'second').hexdigest()[:8]}.xls"
    assert (orig / name).read_bytes() == b"first" and second.read_bytes() == b"second"
    rows = list(csv.DictReader(open(ex / "MANIFEST.tsv", encoding="utf-8"), delimiter="\t"))
    assert [r["original"] for r in rows] == [f"_originals/expand_2026-11-19/{name}", second.relative_to(ex).as_posix()]


def test_the_same_file_again_keeps_one_original(tmp_path):
    ex = tmp_path / "exports"; ex.mkdir()
    name = "ERP_RETAIL_SALES__2026-04-01_2026-11-18.xls"
    orig = ex / "_originals" / "expand_2026-11-19"; orig.mkdir(parents=True)
    (orig / name).write_bytes(b"same")                   # already kept, e.g. by an earlier run whose manifest line was removed
    _make(tmp_path / "a", name, b"same")
    done, problems = ib.process_folder(ex, tmp_path / "a")
    assert not problems and [p.name for p in orig.iterdir()] == [name]
    row, = csv.DictReader(open(ex / "MANIFEST.tsv", encoding="utf-8"), delimiter="\t")
    assert row["original"] == f"_originals/expand_2026-11-19/{name}"

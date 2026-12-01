"""loader.normalise_amazon_api: Amazon Selling Partner API reports -> the loader's CSV layouts (schema 2.26)."""
import csv
import json
from pathlib import Path

from loader import normalise_amazon_api as na
from loader import normalise_amazon_seller_returns as sr

API_MFN = [{"Seller RMA ID": "Merchant RMA ID", "A-to-z claim": "A-to-Z Claim", "Return reason": "Return Reason",
            "SafeT claim ID": "SafeT claim id"}.get(h, h) for h in sr.HEADERS]


def _tsv(path: Path, header, rows, encoding="utf-8"):
    path.write_bytes(("\n".join("\t".join(r) for r in [header] + rows) + "\n").encode(encoding))
    return path


def _csv(path: Path):
    return list(csv.reader(open(path, encoding="utf-8")))


def _mfn_row(item="Tray – Black"):
    vals = dict.fromkeys(sr.HEADERS, " ")
    vals.update({"Order ID": "171-1", "Order date": "01-Nov-2026", "Return request date": "03-Nov-2026", "Merchant SKU": "SWSWA2580",
                 "Item Name": item, "Return quantity": "1", "Return reason": "CR-DEFECTIVE", "Return type": "C-Returns"})
    return [vals[h] for h in sr.HEADERS]


def test_inbox_converts_all_four_reports_with_sidecars(tmp_path):
    raw, out = tmp_path / "raw", tmp_path / "out"
    raw.mkdir()
    _tsv(raw / "AMAZON_FBA_RETURNS__2026-11-01_2026-11-30.tsv", na.FBA_RETURNS,
         [["2026-11-03T05:00:00+00:00", "171-1", "SWSWA2580-FBA", "B0", "X0", "Tray", "1", "DED3", "SELLABLE", "UNWANTED_ITEM", "LPN", ""]])
    _tsv(raw / "AMAZON_MFN_RETURNS__2026-11-01_2026-11-30.tsv", API_MFN, [_mfn_row()], encoding="cp1252")
    _tsv(raw / "AMAZON_FBA_INVENTORY__2026-12-01.tsv", na.FBA_INVENTORY, [["SWSWA2580-FBA"] + ["1"] * (len(na.FBA_INVENTORY) - 1)])
    _tsv(raw / "AMAZON_FBA_LEDGER__2026-11-24_2026-11-30.tsv", na.FBA_LEDGER,
         [["11/24/2026", "X0", "B0", "SWSWA2580-FBA", "Tray", "SELLABLE"] + ["0"] * 13 + ["5", "DED3"]])
    assert na.main(["inbox", str(raw), str(out)]) == 0
    got = sorted(p.name for p in out.glob("*.csv"))
    assert got == ["AMAZON_CUSTOMER_RETURNS__API_2026-11-01_2026-11-30.csv", "AMAZON_FBA_INVENTORY__API_2026-12-01.csv",
                   "AMAZON_FBA_LEDGER__API_2026-11-24_2026-11-30.csv", "AMAZON_SELLER_RETURNS__API_2026-11-01_2026-11-30.csv"]
    ledger = _csv(out / got[2])
    assert ledger[0] == na.FBA_LEDGER and ledger[1][0] == "2026-11-24"
    mfn = _csv(out / got[3])
    assert mfn[0] == sr.HEADERS and mfn[1][1] == "2026-11-01" and mfn[1][sr.HEADERS.index("Item Name")] == "Tray – Black"
    inv = json.loads((out / (got[1] + ".meta.json")).read_text(encoding="utf-8"))
    assert inv["kind"] == "snapshot" and inv["as_of"] == "2026-12-01" and inv["source"] == "AMAZON_FBA_INVENTORY"
    ret = json.loads((out / (got[0] + ".meta.json")).read_text(encoding="utf-8"))
    assert ret["kind"] == "period" and (ret["period_from"], ret["period_to"]) == ("2026-11-01", "2026-11-30")


def test_contracts_match_the_converted_headers():
    contracts = Path(na.__file__).parent / "contracts"
    for source, headers in (("AMAZON_FBA_INVENTORY", na.FBA_INVENTORY), ("AMAZON_FBA_LEDGER", na.FBA_LEDGER),
                            ("AMAZON_CUSTOMER_RETURNS", na.FBA_RETURNS), ("AMAZON_SELLER_RETURNS", sr.HEADERS)):
        c = json.loads((contracts / f"{source}.json").read_text(encoding="utf-8"))
        assert [x["header"] for x in c["columns"]] == headers, source


def test_a_changed_report_is_refused_and_the_others_still_convert(tmp_path, capsys):
    raw, out = tmp_path / "raw", tmp_path / "out"
    raw.mkdir()
    _tsv(raw / "AMAZON_FBA_INVENTORY__2026-12-01.tsv", na.FBA_INVENTORY[:-1] + ["new-column"], [["x"] * len(na.FBA_INVENTORY)])
    _tsv(raw / "AMAZON_FBA_LEDGER__2026-11-24_2026-11-30.tsv", na.FBA_LEDGER,
         [["11/24/2026", "X0", "B0", "S", "T", "SELLABLE"] + ["0"] * 13 + ["5", "DED3"]])
    assert na.main(["inbox", str(raw), str(out)]) == 1
    assert "REFUSED  AMAZON_FBA_INVENTORY" in capsys.readouterr().err
    assert [p.name for p in out.glob("*.csv")] == ["AMAZON_FBA_LEDGER__API_2026-11-24_2026-11-30.csv"]


def test_a_report_without_rows_is_skipped(tmp_path):
    raw, out = tmp_path / "raw", tmp_path / "out"
    raw.mkdir()
    _tsv(raw / "AMAZON_FBA_RETURNS__2026-11-01_2026-11-30.tsv", na.FBA_RETURNS, [])
    assert na.main(["inbox", str(raw), str(out)]) == 0
    assert not list(out.glob("*.csv")) if out.exists() else True

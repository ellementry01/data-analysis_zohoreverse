"""Tests for deploy/export_archive.py (stdlib only; run: python -m pytest deploy/tests -q)."""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import export_archive as ea  # noqa: E402


def put(root: Path, rel: str, body: str = "x", downloaded_at: str | None = None, mtime: dt.datetime | None = None) -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(body, encoding="utf-8")
    if downloaded_at:
        (p.parent / (p.name + ".meta.json")).write_text(json.dumps({"downloaded_at": downloaded_at}), encoding="utf-8")
    if mtime:
        os.utime(p, (mtime.timestamp(), mtime.timestamp()))
    return p


def test_sorts_by_source_type_and_download_day(tmp_path):
    inbox, arc = tmp_path / "_inbox", tmp_path / "arc"
    put(inbox, "expand/ERP_RETAIL_SALES__2026-04-01_2026-12-02__3b9e5740.xlsx", "a", "2026-12-03T04:58:32+00:00")
    put(inbox, "expand/ERP_INVENTORY_SNAPSHOT__2026-12-03__f42f12cf.xls", "b", "2026-12-02T20:00:00+00:00")  # 01:30 IST next day
    put(inbox, "franchise/FRANCHISE_RETAIL_SALES__2026-04-01_2026-12-02__974f66f4.xlsx", "c", "2026-12-03T05:00:00+00:00")
    put(inbox, "portals_raw/2026-12-03/BLINKIT_PB_SOH__2026-12-03.csv", "d")
    put(inbox, "portals_raw/2026-12-03/INSTAMART_BP_SALES__2026-11-26_2026-12-02.xlsx", "e")
    put(inbox, "amazon_raw/2026-12-03/AMAZON_FBA_LEDGER__2026-11-26_2026-12-02.tsv", "f")
    put(inbox, "stock_month_end/6389_InventoryPositionAtallChannels (9).xls", "g", mtime=dt.datetime(2026, 11, 20, 12))
    assert ea.archive(inbox, arc, out=lambda s: None) == 0
    files = sorted(p.relative_to(arc).as_posix() for p in arc.rglob("*") if p.is_file())
    assert files == [
        ea.INDEX,
        "amazon/fba_ledger/2026/2026-12/2026-12-03__AMAZON_FBA_LEDGER__2026-11-26_2026-12-02.tsv",
        "blinkit/soh/2026/2026-12/2026-12-03__BLINKIT_PB_SOH__2026-12-03.csv",
        "expand/inventory_snapshot/2026/2026-12/2026-12-03__ERP_INVENTORY_SNAPSHOT__2026-12-03__f42f12cf.xls",
        "expand/inventory_snapshot/2026/2026-12/2026-12-03__ERP_INVENTORY_SNAPSHOT__2026-12-03__f42f12cf.xls.meta.json",
        "expand/retail_sales/2026/2026-12/2026-12-03__ERP_RETAIL_SALES__2026-04-01_2026-12-02__3b9e5740.xlsx",
        "expand/retail_sales/2026/2026-12/2026-12-03__ERP_RETAIL_SALES__2026-04-01_2026-12-02__3b9e5740.xlsx.meta.json",
        "franchise/retail_sales/2026/2026-12/2026-12-03__FRANCHISE_RETAIL_SALES__2026-04-01_2026-12-02__974f66f4.xlsx",
        "franchise/retail_sales/2026/2026-12/2026-12-03__FRANCHISE_RETAIL_SALES__2026-04-01_2026-12-02__974f66f4.xlsx.meta.json",
        "instamart/sales/2026/2026-12/2026-12-03__INSTAMART_BP_SALES__2026-11-26_2026-12-02.xlsx",
        "manual/stock_month_end/2026/2026-11/2026-11-20__6389_InventoryPositionAtallChannels (9).xls",
    ]
    assert len(ea.read_index(arc)) == 7


def test_converted_and_test_files_are_not_archived(tmp_path):
    inbox, arc = tmp_path / "_inbox", tmp_path / "arc"
    put(inbox, "portals/BLINKIT_SALES__PB_2026-11-26_2026-12-02.xlsx")
    put(inbox, "amazon/AMAZON_FBA_LEDGER__API_2026-11-26_2026-12-02.csv")
    put(inbox, "instamart_inbox_2026-10_backfill/INSTAMART_SALES__BP_2026-10-01_2026-10-31.xlsx")
    put(inbox, "portal_samples_2026-11-30/normalised/BLINKIT_INVENTORY__2026-11-30.xlsx")
    put(inbox, "portals_raw/test_2026-11-29/BLINKIT_PB_SOH__2026-11-29.csv")
    put(inbox, "expand/CONVERT_LOG.tsv")
    ea.archive(inbox, arc, out=lambda s: None)
    assert not (arc / ea.INDEX).exists()


def test_second_run_adds_only_new_files_and_same_bytes_once(tmp_path):
    inbox, arc = tmp_path / "_inbox", tmp_path / "arc"
    put(inbox, "franchise/FRANCHISE_RETAIL_SALES__2026-04-01_2026-12-01__aa.xlsx", "same", "2026-12-02T05:00:00+00:00")
    put(inbox, "franchise_check/2026-12-02/FRANCHISE_RETAIL_SALES__2026-04-01_2026-12-01__aa.xlsx", "same")
    ea.archive(inbox, arc, out=lambda s: None)
    assert len(ea.read_index(arc)) == 1
    put(inbox, "expand/ERP_PENDING_PO__2026-12-03__bb.xlsx", "new", "2026-12-03T05:00:00+00:00")
    ea.archive(inbox, arc, out=lambda s: None)
    assert len(ea.read_index(arc)) == 2
    assert (arc / ea.INDEX).read_text(encoding="utf-8").count("archived\t") == 1


def test_same_name_other_bytes_keeps_both(tmp_path):
    inbox, arc = tmp_path / "_inbox", tmp_path / "arc"
    put(inbox, "portals_raw/2026-12-03/BLINKIT_PB_SOH__2026-12-03.csv", "morning")
    ea.archive(inbox, arc, out=lambda s: None)
    put(inbox, "portals_raw/2026-12-03/BLINKIT_PB_SOH__2026-12-03.csv", "evening")
    ea.archive(inbox, arc, out=lambda s: None)
    names = sorted(p.name for p in (arc / "blinkit/soh/2026/2026-12").iterdir())
    assert len(names) == 2 and names[0] == "2026-12-03__BLINKIT_PB_SOH__2026-12-03.csv"


def test_dry_run_writes_nothing(tmp_path):
    inbox, arc = tmp_path / "_inbox", tmp_path / "arc"
    put(inbox, "expand/ERP_PENDING_PO__2026-12-03__bb.xlsx")
    ea.archive(inbox, arc, dry_run=True, out=lambda s: None)
    assert not arc.exists()


def _server(tmp_path):
    exports, outbox = tmp_path / "exports", tmp_path / "out"
    old, new = dt.datetime(2026, 8, 1, 10, tzinfo=ea.IST), dt.datetime(2026, 12, 2, 10, tzinfo=ea.IST)
    put(exports, "_inbox/expand/ERP_PENDING_PO__2026-08-01__aa.xlsx", "po-old", "2026-08-01T05:00:00+00:00")
    put(exports, "_inbox/expand/ERP_PENDING_PO__2026-08-02__cc.xlsx", "po-old2", "2026-08-02T05:00:00+00:00")
    put(exports, "_inbox/expand/ERP_PENDING_PO__2026-12-02__bb.xlsx", "po-new", "2026-12-02T05:00:00+00:00")
    put(exports, "state/ERP_PENDING_PO__2026-08-01__aa.xlsx", "po-old", mtime=old)
    put(exports, "state/ERP_PENDING_PO__2026-08-02__cc.xlsx", "po-old2", mtime=old + dt.timedelta(days=1))
    put(exports, "state/ERP_PENDING_PO__2026-12-02__bb.xlsx", "po-new", mtime=new)
    put(exports, "snapshots/2026-08-01/ERP_INVENTORY_SNAPSHOT__2026-08-01.xls", "inv-only", mtime=old)
    (exports / "MANIFEST.tsv").write_text(
        "source\tfile\tas_of\tsha256\n"
        "ERP_PENDING_PO\tstate/ERP_PENDING_PO__2026-08-01__aa.xlsx\t2026-08-01\ta\n"
        "ERP_PENDING_PO\tstate/ERP_PENDING_PO__2026-08-02__cc.xlsx\t2026-08-02\tc\n"
        "ERP_PENDING_PO\tstate/ERP_PENDING_PO__2026-12-02__bb.xlsx\t2026-12-02\tb\n"
        "ERP_INVENTORY_SNAPSHOT\tsnapshots/2026-08-01/ERP_INVENTORY_SNAPSHOT__2026-08-01.xls\t2026-08-01\td\n",
        encoding="utf-8")
    ea.archive(exports / "_inbox", outbox, out=lambda s: None)
    return exports, outbox


def confirm(outbox: Path, *shas: str) -> None:
    with open(outbox / ea.RECEIVED, "a", encoding="utf-8") as f:
        for s in shas:
            f.write(f"{s}\t2026-12-03\n")


def test_prune_needs_the_laptops_confirmation(tmp_path):
    exports, outbox = _server(tmp_path)
    ea.prune(exports, outbox, 90, dt.date(2026, 12, 3), apply=True, out=lambda s: None)
    assert len(list((exports / "_inbox/expand").glob("*.xlsx"))) == 3        # nothing confirmed: nothing removed
    assert len((exports / "MANIFEST.tsv").read_text(encoding="utf-8").splitlines()) == 5


def test_prune_removes_old_confirmed_files_keeps_newest_per_source(tmp_path):
    exports, outbox = _server(tmp_path)
    confirm(outbox, *(r["sha256"] for r in ea.read_index(outbox)))
    ea.prune(exports, outbox, 90, dt.date(2026, 12, 3), apply=True, out=lambda s: None)
    assert sorted(p.name for p in (exports / "_inbox/expand").glob("*.xlsx")) == ["ERP_PENDING_PO__2026-12-02__bb.xlsx"]
    assert sorted(p.name for p in (exports / "state").iterdir()) == ["ERP_PENDING_PO__2026-12-02__bb.xlsx"]
    assert (exports / "snapshots/2026-08-01/ERP_INVENTORY_SNAPSHOT__2026-08-01.xls").exists()   # newest of its source
    man = (exports / "MANIFEST.tsv").read_text(encoding="utf-8").splitlines()
    assert len(man) == 3 and man[0].startswith("source\t")
    pruned = (exports / "MANIFEST_PRUNED.tsv").read_text(encoding="utf-8").splitlines()
    assert len(pruned) == 3 and pruned[0].startswith("source\t")
    assert list(outbox.rglob("*.xlsx")) == []                                  # every outbox copy is on the laptop


def test_confirmed_outbox_copy_goes_at_once_working_file_stays(tmp_path):
    exports, outbox = _server(tmp_path)
    new = [r for r in ea.read_index(outbox) if r["downloaded"] == "2026-12-02"]
    confirm(outbox, new[0]["sha256"])
    ea.prune(exports, outbox, 90, dt.date(2026, 12, 3), apply=True, out=lambda s: None)
    assert not (outbox / new[0]["archived"]).exists()
    assert (exports / "_inbox" / new[0]["origin"]).exists()
    assert len(list(outbox.rglob("*.xlsx"))) == 2                              # the unconfirmed ones wait


def test_mode_sets_permissions_of_copies(tmp_path):
    inbox, arc = tmp_path / "_inbox", tmp_path / "arc"
    put(inbox, "expand/ERP_PENDING_PO__2026-12-03__bb.xlsx", "x", "2026-12-03T05:00:00+00:00")
    ea.archive(inbox, arc, mode=0o444, out=lambda s: None)
    f = next(arc.rglob("*.xlsx"))
    assert not os.access(f, os.W_OK)
    os.chmod(f, 0o644)
    for g in arc.rglob("*.meta.json"):
        os.chmod(g, 0o644)


def test_prune_keeps_filed_copies_after_an_unconfirmed_download(tmp_path):
    exports, outbox = _server(tmp_path)
    rows = ea.read_index(outbox)
    confirm(outbox, *(r["sha256"] for r in rows if r["downloaded"] != "2026-08-02"))   # 2 Aug not on the laptop yet
    ea.prune(exports, outbox, 90, dt.date(2026, 12, 3), apply=True, out=lambda s: None)
    assert (exports / "_inbox/expand/ERP_PENDING_PO__2026-08-02__cc.xlsx").exists()
    assert (exports / "state/ERP_PENDING_PO__2026-08-02__cc.xlsx").exists()
    assert not (exports / "state/ERP_PENDING_PO__2026-08-01__aa.xlsx").exists()       # filed before 2 Aug: goes


def test_prune_dry_run_removes_nothing(tmp_path):
    exports, outbox = _server(tmp_path)
    confirm(outbox, *(r["sha256"] for r in ea.read_index(outbox)))
    ea.prune(exports, outbox, 90, dt.date(2026, 12, 3), apply=False, out=lambda s: None)
    assert len(list((exports / "_inbox/expand").glob("*.xlsx"))) == 3
    assert not (exports / "MANIFEST_PRUNED.tsv").exists()


# ---- 3 Dec 2026 review fixes (index row per file, _originals copies, download shas, no index)
def test_index_keeps_rows_of_files_placed_before_a_failure(tmp_path, monkeypatch):
    inbox, arc = tmp_path / "_inbox", tmp_path / "arc"
    put(inbox, "expand/ERP_PENDING_PO__2026-12-02__aa.xlsx", "one", "2026-12-02T05:00:00+00:00")
    put(inbox, "expand/ERP_PENDING_PO__2026-12-03__bb.xlsx", "two", "2026-12-03T05:00:00+00:00")
    real, calls = ea.place, []

    def place(src, dst, mode):
        if not dst.name.endswith(".meta.json"):
            calls.append(dst)
            if len(calls) == 2:
                raise OSError("disk full")
        real(src, dst, mode)

    monkeypatch.setattr(ea, "place", place)
    try:
        ea.archive(inbox, arc, out=lambda s: None)
    except OSError:
        pass
    rows = ea.read_index(arc)
    assert len(rows) == 1 and (arc / rows[0]["archived"]).exists()
    monkeypatch.setattr(ea, "place", real)
    ea.archive(inbox, arc, out=lambda s: None)                                 # the rerun adds only the second file
    assert len(ea.read_index(arc)) == 2
    assert len(list(arc.rglob("*.xlsx"))) == 2


def test_prune_removes_the_originals_copy_with_its_filed_file(tmp_path):
    exports, outbox = _server(tmp_path)
    old = dt.datetime(2026, 8, 1, 10, tzinfo=ea.IST)
    put(exports, "_originals/expand_2026-08-01/ERP_PENDING_PO__2026-08-01.xlsx", "po-old", mtime=old)
    man = exports / "MANIFEST.tsv"
    lines = man.read_text(encoding="utf-8").splitlines()
    lines = [lines[0] + "\toriginal"] + [ln + "\t" for ln in lines[1:]]
    lines[1] = lines[1] + "_originals/expand_2026-08-01/ERP_PENDING_PO__2026-08-01.xlsx"
    man.write_text("\n".join(lines) + "\n", encoding="utf-8")
    confirm(outbox, *(r["sha256"] for r in ea.read_index(outbox)))
    ea.prune(exports, outbox, 90, dt.date(2026, 12, 3), apply=True, out=lambda s: None)
    assert not (exports / "state/ERP_PENDING_PO__2026-08-01__aa.xlsx").exists()
    assert not (exports / "_originals/expand_2026-08-01").exists()            # file gone, empty day folder gone


def test_prune_keeps_a_filed_download_the_laptop_has_not_got(tmp_path):
    exports, outbox = _server(tmp_path)
    old = dt.datetime(2026, 8, 1, 10, tzinfo=ea.IST)
    rows = ea.read_index(outbox)
    new = next(r for r in rows if r["downloaded"] == "2026-12-02")
    put(exports, "state/ERP_PENDING_PO__copy.xlsx", "po-new", mtime=old)       # same bytes as the 2 Dec download, old mtime
    with open(exports / "MANIFEST.tsv", "a", encoding="utf-8") as f:
        f.write(f"ERP_PENDING_PO\tstate/ERP_PENDING_PO__copy.xlsx\t2026-08-01\t{new['sha256']}\n")
    confirm(outbox, *(r["sha256"] for r in rows if r is not new))
    ea.prune(exports, outbox, 90, dt.date(2026, 12, 3), apply=True, out=lambda s: None)
    assert (exports / "state/ERP_PENDING_PO__copy.xlsx").exists()             # its download is not on the laptop
    assert not (exports / "state/ERP_PENDING_PO__2026-08-01__aa.xlsx").exists()


def test_prune_without_an_index_removes_no_filed_file(tmp_path):
    exports, outbox = _server(tmp_path)
    (outbox / ea.INDEX).unlink()
    ea.prune(exports, outbox, 90, dt.date(2026, 12, 3), apply=True, out=lambda s: None)
    assert (exports / "state/ERP_PENDING_PO__2026-08-01__aa.xlsx").exists()
    assert len((exports / "MANIFEST.tsv").read_text(encoding="utf-8").splitlines()) == 5

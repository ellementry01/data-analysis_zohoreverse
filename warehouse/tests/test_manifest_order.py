"""Load order of the files in MANIFEST.tsv (loader/manifest_order.py, 2 Dec 2026 review), case-insensitive file globs and the
PG_BIN lookup in dw.py. No database needed: load_manifest's subprocess call is replaced, nothing is loaded."""
import subprocess
from pathlib import Path

import dw
import load_manifest
import reconcile
from loader.manifest_order import files_of, load_order, loadable
from loader.readers import glob_nocase

COLS = ["source", "file", "as_of", "sha256", "rows", "period", "original", "note"]
# rows in the order they were received (appended by inbox_sync); the path text order is different on purpose
MANIFEST = [
    ("ERP_RETAIL_SALES", "transactional/FY2026-27/ERP_RETAIL_SALES__2026-04-01_2026-11-18.xlsx", ""),
    ("ERP_INVENTORY_SNAPSHOT", "snapshots/2026-11-20/ERP_INVENTORY_SNAPSHOT__2026-11-20.xls", "2026-11-20"),
    ("ERP_RETAIL_SALES", "transactional/FY2026-27/ERP_RETAIL_SALES__2026-04-01_2026-11-18__ff000000.xlsx", ""),
    ("ERP_RETAIL_SALES", "transactional/FY2026-27/ERP_RETAIL_SALES__2026-04-01_2026-11-18__00000000.xlsx", ""),
    ("ERP_INVENTORY_SNAPSHOT", "snapshots/2026-11-20/ERP_INVENTORY_SNAPSHOT__2026-11-20__ff000000.xls", "2026-11-20"),
    ("ERP_INVENTORY_SNAPSHOT", "snapshots/2026-11-19/ERP_INVENTORY_SNAPSHOT__2026-11-19.xls", "2026-11-19"),
    ("ERP_RETAIL_SALES", "_originals/expand_2026-11-19/Retail Sales.xls", ""),
    ("PRODUCT_MASTER", "master/PRODUCT_MASTER__2026-11-01.xlsx", "2026-11-01"),
    ("ERP_RETAIL_SALES", "transactional/FY2025-26/ERP_RETAIL_SALES__2025-04-01_2026-03-31.xlsx", ""),
]


def rows(data=MANIFEST):
    return [dict(zip(COLS, [s, f, a, "", "", "", "", ""])) for s, f, a in data]


def write_manifest(exports: Path, data=MANIFEST):
    lines = ["\t".join(COLS)] + ["\t".join([s, f, a, "", "", "", "", ""]) for s, f, a in data]
    (exports / "MANIFEST.tsv").write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_period_files_load_in_manifest_order_not_path_order():
    got = [r["file"].rsplit("/", 1)[1] for r in load_order(loadable(rows()), load_manifest.ORDER) if r["source"] == "ERP_RETAIL_SALES"]
    assert got == ["ERP_RETAIL_SALES__2026-04-01_2026-11-18.xlsx", "ERP_RETAIL_SALES__2026-04-01_2026-11-18__ff000000.xlsx",
                   "ERP_RETAIL_SALES__2026-04-01_2026-11-18__00000000.xlsx", "ERP_RETAIL_SALES__2025-04-01_2026-03-31.xlsx"]


def test_snapshots_by_as_of_then_manifest_order_and_sources_keep_their_order():
    got = [(r["source"], r["as_of"], r["file"].rsplit("/", 1)[1]) for r in load_order(loadable(rows()), load_manifest.ORDER)]
    assert [s for s, _, _ in got] == ["PRODUCT_MASTER"] + ["ERP_RETAIL_SALES"] * 4 + ["ERP_INVENTORY_SNAPSHOT"] * 3
    assert got[-3:] == [("ERP_INVENTORY_SNAPSHOT", "2026-11-19", "ERP_INVENTORY_SNAPSHOT__2026-11-19.xls"),
                        ("ERP_INVENTORY_SNAPSHOT", "2026-11-20", "ERP_INVENTORY_SNAPSHOT__2026-11-20.xls"),
                        ("ERP_INVENTORY_SNAPSHOT", "2026-11-20", "ERP_INVENTORY_SNAPSHOT__2026-11-20__ff000000.xls")]
    assert not any(f.startswith("Retail Sales") for _, _, f in got)          # _originals are never loaded


def test_a_file_appended_by_the_daily_sync_loads_last_within_its_source():
    data = MANIFEST + [("ERP_RETAIL_SALES", "transactional/FY2026-27/ERP_RETAIL_SALES__2026-04-01_2026-11-19.xlsx", "")]
    sales = [r for r in load_order(loadable(rows(data)), load_manifest.ORDER) if r["source"] == "ERP_RETAIL_SALES"]
    assert sales[-1]["file"].endswith("2026-04-01_2026-11-19.xlsx")


def test_load_manifest_and_reconcile_use_the_same_order(tmp_path, monkeypatch):
    write_manifest(tmp_path)
    calls = []
    monkeypatch.setattr(load_manifest.subprocess, "run",
                        lambda cmd, **kw: calls.append(cmd) or subprocess.CompletedProcess(cmd, 0, "ok", ""))
    assert load_manifest.main([str(tmp_path), "--dry-run", "--only", "ERP_RETAIL_SALES"]) == 0
    loaded = [Path(c[5]) for c in calls]
    assert loaded == [p.resolve() for p in reconcile.files(tmp_path, "ERP_RETAIL_SALES")] \
        == [p.resolve() for p in files_of(tmp_path, "ERP_RETAIL_SALES")]
    assert loaded[0].name == "ERP_RETAIL_SALES__2026-04-01_2026-11-18.xlsx" and all("--dry-run" in c for c in calls)


def test_glob_nocase_matches_upper_case_extensions_like_windows(tmp_path):
    for n in ["AMAZON_a.tsv", "AMAZON_b.TSV", "amazon_c.Tsv", "OTHER.tsv", "AMAZON_d.tsv.bak"]:
        (tmp_path / n).write_text("x")
    assert [p.name for p in glob_nocase(tmp_path, "AMAZON_*.tsv")] == ["AMAZON_a.tsv", "AMAZON_b.TSV", "amazon_c.Tsv"]
    assert glob_nocase(tmp_path / "missing", "*.csv") == []


def test_pg_bin_env_then_windows_folder_then_path(tmp_path, monkeypatch):
    monkeypatch.setenv("PG_BIN", str(tmp_path))
    assert dw.find_pg_bin() == tmp_path
    monkeypatch.delenv("PG_BIN")
    monkeypatch.setattr(dw, "WINDOWS_PG_BIN", tmp_path)                       # the Windows folder exists
    assert dw.find_pg_bin() == tmp_path
    monkeypatch.setattr(dw, "WINDOWS_PG_BIN", tmp_path / "no-such-folder")    # Linux: found on PATH
    monkeypatch.setattr(dw.shutil, "which", lambda name: "/usr/bin/psql" if name == "psql" else None)
    assert dw.find_pg_bin() == Path("/usr/bin")

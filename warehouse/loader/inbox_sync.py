"""
Files the reports the daily Expand export left in a folder (exports/_inbox/expand) into the exports tree, exactly where the loader expects them.

    python -m loader.inbox_sync <exports_dir> --from-dir <folder>              # a folder with report + .meta.json pairs
    add --dry-run to see what would be filed; then run load_manifest.py, dw.py transform run and reconcile.py as usual

For every `<name>.meta.json` (written by expand-data-sync) whose report file is present, this:
  1. checks the file's sha256 against the sidecar (a damaged or half-uploaded file is refused, never filed);
  2. keeps the report as received under exports/_originals/expand_<date>/;
  3. copies it to the path the manifest convention uses (transactional/FY.../, snapshots/<date>/, state/) and appends one line
     to exports/MANIFEST.tsv;
  4. skips anything already in the manifest (same sha256), so running it twice does nothing the second time.
Reports are never modified. Overlapping year-to-date files are fine: the warehouse keeps, per bill, the newest file's row.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import shutil
import sys
from datetime import date
from pathlib import Path

MANIFEST_COLS = ["source", "file", "as_of", "sha256", "rows", "period", "original", "note"]
# Sources the daily export may put in the manifest (a verified loader contract exists and the export's layout matches it).
ALLOWED = {"ERP_INVENTORY_SNAPSHOT", "ERP_PURCHASE_ORDER", "ERP_RETAIL_SALES", "ERP_DOMESTIC_SALES", "ERP_RETAIL_RETURN",
           "ERP_DOMESTIC_RETURN", "ERP_STOCK_TRANSFER_OUT", "ERP_STOCK_TRANSFER_IN", "ERP_ITEM_MASTER",
           "ERP_STOCK_LISTING", "ERP_GOODS_IN_TRANSIT", "ERP_PURCHASE_GRN", "ERP_ISSUE_TO_CHANNEL", "ERP_RECEIPT_FROM_CHANNEL",
           "ERP_PENDING_PO", "ERP_PRODUCT_MASTER_LIST",   # 2.20
           # quick-commerce portal downloads, converted to these contracts by loader.normalise_qc_portals (30 Nov 2026)
           "BLINKIT_SALES", "BLINKIT_INVENTORY", "INSTAMART_SALES", "INSTAMART_INVENTORY",
           # Amazon Selling Partner API reports, converted by loader.normalise_amazon_api (1 Dec 2026, schema 2.26)
           "AMAZON_CUSTOMER_RETURNS", "AMAZON_SELLER_RETURNS", "AMAZON_FBA_INVENTORY", "AMAZON_FBA_LEDGER",
           # the franchise stores' own Expand (server10), same layouts as the ERP_* reports (2.29, 1 Dec 2026)
           "FRANCHISE_RETAIL_SALES", "FRANCHISE_RETAIL_RETURN", "FRANCHISE_INVENTORY_SNAPSHOT"}
# Sources the daily export only collects (sidecar says load=false, or no contract yet): kept under exports/_collected/<source>/,
# never added to the manifest, so the loader is not stopped by a layout it does not know yet.
COLLECT_ONLY = {"ERP_PURCHASE_ORDER", "ERP_ITEM_MASTER",     # raw layouts differ from the hand-edited files their contracts were made from
                "FRANCHISE_DOMESTIC_SALES", "FRANCHISE_RECEIPT_FROM_CHANNEL"}   # franchise Expand, kept for later (2.29)


class SyncError(ValueError):
    pass


def sha256_of(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def fy_label(d: date) -> str:
    s = d.year if d.month >= 4 else d.year - 1
    return f"FY{s}-{str(s + 1)[2:]}"


def target_path(meta: dict) -> tuple[str, str, str]:
    """(relative path in exports/, as_of for the manifest, period text for the manifest)."""
    src, kind, ext = meta["source"], meta["kind"], Path(meta["original_name"]).suffix.lower() or ".xls"
    if kind == "period":
        a, b = meta["period_from"], meta["period_to"]
        return f"transactional/{fy_label(date.fromisoformat(b))}/{src}__{a}_{b}{ext}", "", f"{a}..{b}"
    if kind == "snapshot":
        d = meta["as_of"]
        return f"snapshots/{d}/{src}__{d}{ext}", d, ""
    if kind == "state":
        d = meta["as_of"]
        fy_day = meta.get("period_to") or d              # the financial year the report covers, not the day it was run
        # 2 Dec 2026 review: single quotes inside the f-string (double quotes there need Python 3.12+)
        span = f"{meta['period_from']}..{meta['period_to']}, " if meta.get("period_from") and meta.get("period_to") else ""
        return f"state/{src}__{fy_label(date.fromisoformat(fy_day))}{ext}", d, f"{span}as of {d}"
    if kind == "master":
        d = meta["as_of"]
        return f"master/{src}__{d}{ext}", d, ""
    raise SyncError(f"unknown kind {kind!r}")


# Security review S5 (2 Dec 2026): the exports hold customer data. On Linux every folder this creates is 0700 and every file
# it writes 0600 (shutil.copy2 would copy the inbox file's own mode, umask or not). Windows is left as it is.
PRIVATE = os.name == "posix"


def private_dir(path: Path) -> None:
    """mkdir -p; on POSIX the folders it creates are 0700 (folders that exist already are not touched)."""
    if not PRIVATE:
        path.mkdir(parents=True, exist_ok=True)
        return
    for d in reversed([p for p in (path, *path.parents) if not p.exists()]):
        d.mkdir(mode=0o700, exist_ok=True)
        os.chmod(d, 0o700)


def private_copy(src: Path, dest: Path) -> None:
    shutil.copy2(src, dest)
    if PRIVATE:
        os.chmod(dest, 0o600)


def collect_one(exports: Path, report: Path, meta: dict, dry_run: bool = False) -> str:
    """Keep a report the loader cannot read yet, unchanged, under exports/_collected/<source>/. No manifest line."""
    dest = exports / "_collected" / meta["source"] / report.name
    if dest.exists():
        # 2 Dec 2026 review (Batch C): a DIFFERENT file with an already-collected name was skipped and lost. The same file
        # again is still skipped; a different one is kept beside it with a __<sha8> suffix, as for _originals (B7).
        sha = sha256_of(report)
        if sha256_of(dest) == sha:
            return "skipped (already collected)"
        dest = dest.with_name(dest.stem + f"__{sha[:8]}" + dest.suffix)
        if dest.exists() and sha256_of(dest) == sha:
            return "skipped (already collected)"
    if dry_run:
        return f"would collect as {dest.relative_to(exports).as_posix()}"
    private_dir(dest.parent)
    private_copy(report, dest)
    private_copy(report.with_name(report.name + ".meta.json"), dest.with_name(dest.name + ".meta.json"))
    return f"collected as {dest.relative_to(exports).as_posix()} (not loaded: no contract for this layout yet)"


def read_manifest(exports: Path) -> list[dict]:
    p = exports / "MANIFEST.tsv"
    return list(csv.DictReader(open(p, encoding="utf-8"), delimiter="\t")) if p.exists() else []


def append_manifest(exports: Path, row: dict) -> None:
    p = exports / "MANIFEST.tsv"
    new = not p.exists()
    with open(p, "a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=MANIFEST_COLS, delimiter="\t", lineterminator="\n")
        if new:
            w.writeheader()
        w.writerow({c: row.get(c, "") for c in MANIFEST_COLS})
    if new and PRIVATE:
        os.chmod(p, 0o600)


def file_one(exports: Path, report: Path, meta: dict, known: set[str], dry_run: bool = False) -> str:
    sha = sha256_of(report)
    if sha != meta["sha256"]:
        raise SyncError(f"{report.name}: checksum differs from the sidecar (damaged or half-uploaded): not filed")
    if meta.get("load") is False:
        if meta["source"] not in COLLECT_ONLY:
            raise SyncError(f"{report.name}: source {meta['source']} is not one the daily export may collect")
        return collect_one(exports, report, meta, dry_run)
    if meta["source"] not in ALLOWED:
        raise SyncError(f"{report.name}: source {meta['source']} is not one the daily export is allowed to file")
    if sha in known:
        return "skipped (already in the manifest)"
    rel, as_of, period = target_path(meta)
    dest = exports / rel
    if dest.exists() and sha256_of(dest) != sha:
        # the same period was exported again with different content: keep both, the newest (later in the manifest) wins in the warehouse
        dest = dest.with_name(dest.stem + f"__{sha[:8]}" + dest.suffix)
        rel = dest.relative_to(exports).as_posix()
    if dry_run:
        return f"would file as {rel}"
    origin = meta.get("origin", "expand")          # "expand" (ERP export) or "portals" (Blinkit / Instamart, 30 Nov 2026)
    orig_dir = exports / "_originals" / f"{origin}_{meta['downloaded_at'][:10]}"
    private_dir(orig_dir)
    orig = orig_dir / report.name
    if orig.exists() and sha256_of(orig) != sha:
        # 2 Dec 2026 review B7: a different file of the same name the same day never replaces the copy as received:
        # keep both (the same file again is copied over itself, as before)
        orig = orig.with_name(orig.stem + f"__{sha[:8]}" + orig.suffix)
    private_copy(report, orig)
    private_dir(dest.parent)
    private_copy(report, dest)
    how = "daily Expand export" if origin == "expand" else "daily portal download, converted by loader.normalise_qc_portals"
    append_manifest(exports, {"source": meta["source"], "file": rel, "as_of": as_of, "sha256": sha, "rows": "", "period": period,
                              "original": orig.relative_to(exports).as_posix(),
                              "note": f"{how}, downloaded {meta['downloaded_at']}"
                                      + ("; as-of assumed: the day it was downloaded" if as_of and origin == "expand" else "")})
    known.add(sha)
    return f"filed as {rel}"


def process_folder(exports: Path, folder: Path, dry_run: bool = False) -> tuple[list[str], list[str]]:
    known = {r["sha256"] for r in read_manifest(exports)}
    done, problems = [], []
    for side in sorted(folder.glob("*.meta.json")):
        report = side.with_name(side.name[: -len(".meta.json")])
        if not report.exists():
            problems.append(f"{side.name}: report file missing")
            continue
        try:
            done.append(f"{report.name}: {file_one(exports, report, json.loads(side.read_text(encoding='utf-8')), known, dry_run)}")
        except (SyncError, KeyError, ValueError) as e:
            problems.append(f"{report.name}: {e}")
    return done, problems


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("exports", type=Path)
    ap.add_argument("--from-dir", type=Path, required=True)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    done, problems = process_folder(a.exports, a.from_dir, a.dry_run)
    for line in done:
        print(line)
    for line in problems:
        print("PROBLEM:", line)
    print(f"{len(done)} handled, {len(problems)} problem(s)" + ("; now run load_manifest.py, dw.py transform run, reconcile.py" if done and not a.dry_run else ""))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

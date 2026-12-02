"""
Loads every file listed in an exports MANIFEST.tsv, in a safe order, through the normal loader (dw.py loader load).

    python load_manifest.py <exports_dir> [--dry-run] [--only SOURCE ...]

Order: product master, then transactional files (in the order received = manifest row order, so re-exports win), PO state exports,
stock snapshots, dispatch, platform sell-out. Snapshot / state / master rows must carry their as-of date in the
manifest. A file already loaded (same bytes) is skipped by the loader itself. The run stops at the first rejected file.
Use DW_DATABASE to load into another database (e.g. a trial copy).
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from loader.manifest_order import load_order, loadable, read_manifest

HERE = Path(__file__).resolve().parent
ORDER = ["PRODUCT_MASTER", "PRODUCT_RANGE", "ERP_ITEM_MASTER", "ERP_PRODUCT_MASTER_LIST", "ERP_RETAIL_SALES", "ERP_DOMESTIC_SALES", "ERP_RETAIL_RETURN", "ERP_DOMESTIC_RETURN",
         "ERP_STOCK_TRANSFER_OUT", "ERP_STOCK_TRANSFER_IN", "ERP_PURCHASE_ORDER", "ERP_PENDING_PO", "ERP_GRN_REGISTER", "ERP_PURCHASE_GRN",
         "ERP_ISSUE_TO_CHANNEL", "ERP_RECEIPT_FROM_CHANNEL", "ERP_INVENTORY_SNAPSHOT", "ERP_STOCK_LISTING", "ERP_GOODS_IN_TRANSIT",
         "BLINKIT_INVENTORY", "INSTAMART_INVENTORY", "WMS_DISPATCH", "BLINKIT_SALES", "INSTAMART_SALES",
         "AMAZON_CUSTOMER_RETURNS", "AMAZON_SELLER_RETURNS", "ERP_DOC_STOCK_MOVEMENT",
         "SKU_PLANNING_MASTER", "AMAZON_FBA_INVENTORY", "AMAZON_FBA_LEDGER",
         "FRANCHISE_RETAIL_SALES", "FRANCHISE_RETAIL_RETURN", "FRANCHISE_INVENTORY_SNAPSHOT"]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("exports", type=Path); ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--only", nargs="*"); ap.add_argument("--loaded-by", default="load_manifest")
    a = ap.parse_args(argv)
    # 2 Dec 2026 review: a source's files load in the order they were received (manifest row order; snapshot / state /
    # master by as_of first), not by path text, so batch ids follow download order and the newest file wins in staging.
    # reconcile.py takes its "latest file" from the same helper.
    rows = [r for r in load_order(loadable(read_manifest(a.exports)), ORDER) if not a.only or r["source"] in a.only]
    for r in rows:
        cmd = [sys.executable, str(HERE / "dw.py"), "loader", "load", r["source"], str((a.exports / r["file"]).resolve()),
               "--loaded-by", a.loaded_by]
        if r["as_of"]:
            cmd += ["--as-of", r["as_of"]]
            if "as-of assumed" in (r.get("note") or "").lower():
                cmd += ["--as-of-assumed"]
        if a.dry_run:
            cmd += ["--dry-run"]
        p = subprocess.run(cmd, capture_output=True, text=True)
        out = (p.stdout + p.stderr).strip().splitlines()
        print(f"[{p.returncode}] {r['file']}: {out[0] if out else ''}")
        for extra in out[1:]:
            print("     ", extra)
        if p.returncode not in (0, 3):                 # 3 = already loaded, nothing done
            print("stopped: fix the file or the contract, then run again (loaded files are skipped)")
            return p.returncode
    return 0


if __name__ == "__main__":
    sys.exit(main())

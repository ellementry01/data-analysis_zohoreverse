"""
Builds loader/lookups/platform_item_sku.csv: which of our SKUs each Blinkit / Instamart item id is (30 Nov 2026).

    python -m loader.build_platform_item_lookup <exports_dir> [--portal-dir <folder of portal downloads>]

The portal downloads (Blinkit PartnersBiz, Instamart Supply / Brand portals) carry the platform's item id, not our SKU;
the team used to type the SKU in by hand. Matches, strongest first:
  1. EAN: the platform file's barcode (Blinkit 'upc') equals core.dim_product.ean_code (needs PG env for ellementry_dw);
  2. LABELLED: the hand-labelled monthly sell-out files (exports/sellout/*) map that id to exactly ONE SKU.
An id the labelled files map to several SKUs is written with an empty sku_code and the candidates in `note`: the owner
decides; it is never guessed. Rows already in the file with matched_by = OWNER are kept as they are (hand answers win).
"""
from __future__ import annotations

import argparse
import csv
import os
import re
import sys
from collections import defaultdict
from pathlib import Path

from openpyxl import load_workbook

from loader.readers import glob_nocase

HERE = Path(__file__).parent
LOOKUP = HERE / "lookups" / "platform_item_sku.csv"
COLS = ["platform", "item_id", "sku_code", "matched_by", "note"]
SKU = re.compile(r"^[A-Z]{4,6}\d{3,5}[A-Z0-9-]*$")
LABELLED = {"BLINKIT": ("BLINKIT_SALES", "Item Id", "ELLE SKU"), "INSTAMART": ("INSTAMART_SALES", "ITEM_CODE", "Elle SKU")}


def read_lookup(path: Path = LOOKUP) -> dict[tuple[str, str], dict]:
    if not path.exists():
        return {}
    with open(path, encoding="utf-8", newline="") as f:
        return {(r["platform"], r["item_id"]): r for r in csv.DictReader(f)}


def labelled(exports: Path) -> dict[tuple[str, str], set[str]]:
    out = defaultdict(set)
    for platform, (source, item_h, sku_h) in LABELLED.items():
        for p in glob_nocase(exports / "sellout", f"{source}__*.xlsx"):     # 2 Dec 2026 review: .XLSX too on Linux
            wb = load_workbook(p, read_only=True)
            rows = wb.active.iter_rows(values_only=True)
            head = [None if h is None else str(h).strip() for h in next(rows)]
            ii, si = head.index(item_h), head.index(sku_h)
            for r in rows:
                if r[ii] not in (None, "") and r[si] not in (None, "") and SKU.match(str(r[si]).strip()):
                    out[(platform, str(r[ii]).strip())].add(str(r[si]).strip())
            wb.close()
    return out


def portal_eans(portal_dir: Path | None) -> dict[tuple[str, str], str]:
    """Blinkit item id -> barcode, from PartnersBiz bulk PO files (column 'upc')."""
    out = {}
    if portal_dir:
        for p in glob_nocase(portal_dir, "*.csv"):                          # 2 Dec 2026 review: .CSV too on Linux
            with open(p, encoding="utf-8-sig", newline="") as f:
                r = csv.DictReader(f)
                if r.fieldnames and {"item_id", "upc", "po_number"} <= set(r.fieldnames):
                    for row in r:
                        if row["upc"].strip():
                            out[("BLINKIT", row["item_id"].strip())] = row["upc"].strip()
    return out


def ean_to_sku(eans: set[str]) -> dict[str, str]:
    if not eans:
        return {}
    import psycopg
    with psycopg.connect(dbname=os.environ.get("DW_DATABASE", "ellementry_dw")) as c:
        rows = c.execute("SELECT ean_code, min(sku_code), count(*) FROM core.dim_product "
                         "WHERE ean_code = ANY(%s) AND NOT is_unknown_member GROUP BY ean_code", (sorted(eans),)).fetchall()
    return {e: s for e, s, n in rows if n == 1}


def build(exports: Path, portal_dir: Path | None) -> list[dict]:
    old = read_lookup()
    rows = {k: v for k, v in old.items() if v["matched_by"] == "OWNER"}
    eans = portal_eans(portal_dir)
    by_ean = ean_to_sku(set(eans.values()))
    for key, ean in eans.items():
        if key not in rows and ean in by_ean:
            rows[key] = {"platform": key[0], "item_id": key[1], "sku_code": by_ean[ean], "matched_by": "EAN", "note": f"barcode {ean}"}
    for key, skus in labelled(exports).items():
        if key in rows:
            if rows[key]["matched_by"] == "EAN" and skus != {rows[key]["sku_code"]}:
                rows[key]["note"] += f"; labelled files say {', '.join(sorted(skus))}"
            continue
        if len(skus) == 1:
            rows[key] = {"platform": key[0], "item_id": key[1], "sku_code": next(iter(skus)), "matched_by": "LABELLED", "note": ""}
        else:
            rows[key] = {"platform": key[0], "item_id": key[1], "sku_code": "", "matched_by": "AMBIGUOUS",
                         "note": "labelled files give several SKUs: " + ", ".join(sorted(skus)) + " (owner to decide)"}
    return [rows[k] for k in sorted(rows)]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m loader.build_platform_item_lookup")
    ap.add_argument("exports", type=Path); ap.add_argument("--portal-dir", type=Path)
    a = ap.parse_args(argv)
    rows = build(a.exports, a.portal_dir)
    LOOKUP.parent.mkdir(exist_ok=True)
    with open(LOOKUP, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, COLS, lineterminator="\n"); w.writeheader(); w.writerows(rows)
    by = defaultdict(int)
    for r in rows:
        by[(r["platform"], r["matched_by"])] += 1
    print(f"wrote {len(rows)} rows -> {LOOKUP}: " + ", ".join(f"{p} {m} {n}" for (p, m), n in sorted(by.items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())

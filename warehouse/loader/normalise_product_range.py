"""
Turns the owner's product range master (e.g. "NEw mastor - Nov -2026.xlsx", sheet "New Mastor Recomendation") into one
CSV in the PRODUCT_RANGE contract layout (schema 2.25, 1 Dec 2026): one row per SKU with the owner's Keep / Remove
decision. Owner, 1 Dec 2026: the products marked Keep are the ones we sell now; everything else is discontinued.

    python -m loader.normalise_product_range <master.xlsx> <out.csv> [--log NORMALISE_LOG.tsv]

What changes, and nothing else:
  * the photos (column 'Image') are dropped, and the totals row above the header;
  * the sheet has three columns headed 'Status'; they are told apart by position and renamed: the first (BFPD, Regular,
    New Launch) stays 'Status', the second (Keep / Remove) becomes 'Decision', the third (Seasonal) becomes 'Season';
    column 'L' (Carry forward, New Launch, Gifting ...) becomes 'Range';
  * 'keep' / 'remove' in any case become 'Keep' / 'Remove'; values are trimmed; numbers are written as they are.
A missing column, a SKU that appears twice, or a decision other than Keep / Remove stops the run.
The workbook's date is not inside it: load it with --as-of <the date of the master>.
"""
from __future__ import annotations

import argparse
import csv
import re
import sys
from pathlib import Path

from openpyxl import load_workbook

# output header -> (the sheet's header, which occurrence of it: 0 = first)
COLUMNS = [("SKU", ("SKU number", 0)), ("Product Name", ("Description", 0)), ("Range", ("L", 0)), ("Category", ("Category", 0)),
           ("Status", ("Status", 0)), ("Decision", ("Status", 1)), ("Season", ("Status", 2)),
           ("Net Sale Qty", ("Net Sale Qty", 0)), ("Net Sale Value", ("Net Sale Value", 0)), ("WB Top SKU", ("WB Top SKU", 0)),
           ("MP Top SKU", ("MP Top SKU", 0)), ("QC Top SKU", ("QC Top SKU", 0)), ("Furniture Status", ("Furniture Status", 0)),
           ("WH Stock", ("WH Stock", 0)), ("Pending Order", ("Pending order", 0)), ("Supplier", ("Supplier Name", 0)),
           ("Cost", ("Cost", 0)), ("MRP", ("MRP", 0)), ("MOQ", ("MOQ", 0)), ("MRT", ("MRT", 0)),
           ("Components", ("Components details", 0))]
HEADERS = [c for c, _ in COLUMNS]
DECISIONS = {"keep": "Keep", "remove": "Remove"}


class LayoutError(Exception):
    pass


def _key(h) -> str:
    return re.sub(r"\s+", " ", str(h or "")).strip().lower()


def _text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return re.sub(r"\s+", " ", str(v)).strip()


def read_rows(path: Path) -> tuple[list[tuple], dict[str, int], int]:
    ws = load_workbook(path, data_only=True, read_only=True).worksheets[0]
    rows = list(ws.iter_rows(values_only=True))
    head_at = next((i for i, r in enumerate(rows[:10]) if "sku number" in [_key(h) for h in r]), None)
    if head_at is None:
        raise LayoutError(f"{path.name}: no header row with 'SKU number' in the first 10 rows of '{ws.title}'")
    header = [_key(h) for h in rows[head_at]]
    pos = {}
    for out, (src, nth) in COLUMNS:
        at = [i for i, h in enumerate(header) if h == _key(src)]
        if len(at) <= nth:
            raise LayoutError(f"{path.name}: column '{src}'" + (f" (occurrence {nth + 1})" if nth else "") + " not found")
        pos[out] = at[nth]
    return rows[head_at + 1:], pos, head_at + 2


def normalise(path: Path) -> tuple[list[list[str]], dict]:
    body, pos, first = read_rows(path)
    out, seen, skipped = [], {}, 0
    for n, row in enumerate(body, start=first):
        vals = {c: _text(row[i]) if i < len(row) else "" for c, i in pos.items()}
        if not vals["SKU"]:
            skipped += any(_text(v) for v in row)
            continue
        vals["SKU"] = vals["SKU"].upper()
        if vals["SKU"] in seen:
            raise LayoutError(f"{path.name} row {n}: SKU {vals['SKU']} appears twice (also row {seen[vals['SKU']]})")
        seen[vals["SKU"]] = n
        if vals["Decision"].lower() not in DECISIONS:
            raise LayoutError(f"{path.name} row {n}: SKU {vals['SKU']} has decision '{vals['Decision']}', not Keep or Remove")
        vals["Decision"] = DECISIONS[vals["Decision"].lower()]
        out.append([vals[c] for c in HEADERS])
    keep = sum(r[HEADERS.index("Decision")] == "Keep" for r in out)
    return out, {"rows": len(out), "keep": keep, "remove": len(out) - keep, "skipped_without_sku": skipped}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("master", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--log", type=Path)
    a = ap.parse_args(argv)
    if a.out.suffix.lower() != ".csv":
        print("usage: <master.xlsx> <out.csv>", file=sys.stderr); return 2
    try:
        rows, st = normalise(a.master)
    except LayoutError as e:
        print(f"REFUSED  {e}", file=sys.stderr); return 1
    a.out.parent.mkdir(parents=True, exist_ok=True)
    with open(a.out, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(HEADERS); w.writerows(rows)
    note = (f"{st['rows']} SKUs ({st['keep']} Keep, {st['remove']} Remove); photos and the totals row dropped; the three "
            f"'Status' columns renamed Status / Decision / Season, 'L' renamed Range; {st['skipped_without_sku']} row(s) "
            f"without a SKU skipped")
    print(f"wrote {a.out}: {note}")
    if a.log:
        new = not a.log.exists()
        with open(a.log, "a", encoding="utf-8", newline="\n") as f:
            if new:
                f.write("workbook\tsheet\trows\tsource\tchanges\n")
            f.write(f"{a.master.name}\tfirst sheet\t{st['rows']}\tPRODUCT_RANGE\t{note}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

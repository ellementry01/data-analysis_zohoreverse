"""
Turns the Amazon reports the daily export downloads through the Selling Partner API (expand-data-sync, sync/amazon.py,
1 Dec 2026) into CSV files in the loader's layouts, each with the .meta.json loader.inbox_sync files it by.

    python -m loader.normalise_amazon_api inbox <raw folder> <out folder> [--log CONVERT_LOG.tsv]

    AMAZON_FBA_RETURNS__<from>_<to>.tsv    -> AMAZON_CUSTOMER_RETURNS (same 12 columns as the Seller Central download)
    AMAZON_MFN_RETURNS__<from>_<to>.tsv    -> AMAZON_SELLER_RETURNS (via loader.normalise_amazon_seller_returns: dates
                                              rewritten as yyyy-mm-dd, the API's header spellings mapped)
    AMAZON_FBA_INVENTORY__<date>.tsv       -> AMAZON_FBA_INVENTORY (Amazon's stock per listing SKU on that day)
    AMAZON_FBA_LEDGER__<from>_<to>.tsv     -> AMAZON_FBA_LEDGER (daily stock movements per Amazon warehouse; dates
                                              rewritten from 11/24/2026 to 2026-11-24)
What changes, and nothing else: tab-separated becomes comma-separated UTF-8 (Amazon writes some reports in
Windows-1252), values are trimmed, and the dates named above are rewritten. A report whose columns differ from the
expected list stops that file (the others still convert). A report with no data rows is skipped.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import re
import sys
from pathlib import Path

from loader import normalise_amazon_seller_returns as sr
from loader.readers import glob_nocase

FBA_RETURNS = ["return-date", "order-id", "sku", "asin", "fnsku", "product-name", "quantity", "fulfillment-center-id",
               "detailed-disposition", "reason", "license-plate-number", "customer-comments"]
FBA_INVENTORY = ["sku", "fnsku", "asin", "product-name", "condition", "your-price", "mfn-listing-exists", "mfn-fulfillable-quantity",
                 "afn-listing-exists", "afn-warehouse-quantity", "afn-fulfillable-quantity", "afn-unsellable-quantity",
                 "afn-reserved-quantity", "afn-total-quantity", "per-unit-volume", "afn-inbound-working-quantity",
                 "afn-inbound-shipped-quantity", "afn-inbound-receiving-quantity", "afn-researching-quantity",
                 "afn-reserved-future-supply", "afn-future-supply-buyable", "afn-fc-transfer-quantity", "afn-onhand-buyable-quantity",
                 "store"]
FBA_LEDGER = ["Date", "FNSKU", "ASIN", "MSKU", "Title", "Disposition", "Starting Warehouse Balance", "In Transit Between Warehouses",
              "Receipts", "Customer Shipments", "Customer Returns", "Vendor Returns", "Warehouse Transfer In/Out", "Found", "Lost",
              "Damaged", "Disposed", "Other Events", "Ending Warehouse Balance", "Unknown Events", "Location"]

# raw file prefix -> (loader source, expected columns (None = the seller returns converter checks), filing kind)
KINDS = {"AMAZON_FBA_RETURNS": ("AMAZON_CUSTOMER_RETURNS", FBA_RETURNS, "period"),
         "AMAZON_MFN_RETURNS": ("AMAZON_SELLER_RETURNS", None, "period"),
         "AMAZON_FBA_INVENTORY": ("AMAZON_FBA_INVENTORY", FBA_INVENTORY, "snapshot"),
         "AMAZON_FBA_LEDGER": ("AMAZON_FBA_LEDGER", FBA_LEDGER, "period")}


class LayoutError(Exception):
    pass


def _text(path: Path) -> str:
    data = path.read_bytes()
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252")


def read_tsv(path: Path, expected: list[str], quoted: bool = False) -> list[list[str]]:
    """quoted=False (returns, inventory): Amazon writes the values as they are, so '"' is an ordinary character (item
    names carry inch marks, and one may start with '"'). quoted=True (the ledger): Amazon wraps every value in '"'.
    2 Dec 2026 review B4: the unquoted reports were read with quote handling, so a value starting with '"' swallowed
    the tabs after it and broke the day's file."""
    rows = list(csv.reader(_text(path).splitlines(), delimiter="\t",
                           quoting=csv.QUOTE_MINIMAL if quoted else csv.QUOTE_NONE))
    if not rows:
        return []
    header = [h.strip() for h in rows[0]]
    if header != expected:
        missing = [h for h in expected if h not in header]
        extra = [h for h in header if h not in expected]
        raise LayoutError(f"columns differ from the expected report (missing {missing}, unexpected {extra})")
    out = []
    for n, row in enumerate(rows[1:], start=2):
        if not any(v.strip() for v in row):
            continue
        if len(row) != len(expected):
            raise LayoutError(f"row {n}: {len(row)} values, expected {len(expected)}")
        out.append([v.strip() for v in row])
    return out


def _us_date(v: str, where: str) -> str:
    try:
        return dt.datetime.strptime(v, "%m/%d/%Y").date().isoformat()
    except ValueError:
        raise LayoutError(f"{where}: date '{v}' is not like 11/24/2026") from None


def convert(prefix: str, path: Path) -> tuple[list[str], list[list[str]]]:
    source, expected, _ = KINDS[prefix]
    if prefix == "AMAZON_MFN_RETURNS":
        try:
            return sr.HEADERS, sr.read_report(path)
        except sr.LayoutError as e:
            raise LayoutError(str(e)) from None
    rows = read_tsv(path, expected, quoted=prefix == "AMAZON_FBA_LEDGER")
    if prefix == "AMAZON_FBA_LEDGER":
        for n, r in enumerate(rows, start=2):
            r[0] = _us_date(r[0], f"row {n}")
    return expected, rows


def sha256_of(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def convert_file(path: Path, out_dir: Path) -> str | None:
    m = re.match(r"^(AMAZON_[A-Z_]+?)__(\d{4}-\d{2}-\d{2})(?:_(\d{4}-\d{2}-\d{2}))?\.tsv$", path.name)
    if not m or m[1] not in KINDS:
        return None
    prefix, d1, d2 = m[1], m[2], m[3]
    source, _, kind = KINDS[prefix]
    header, rows = convert(prefix, path)
    if not rows:
        return f"{path.name}\t{source}\t\t\tno data rows: skipped"
    stamp = f"{d1}_{d2}" if d2 else d1
    out = out_dir / f"{source}__API_{stamp}.csv"
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(header); w.writerows(rows)
    meta = {"source": source, "origin": "amazon-api", "original_name": out.name, "sha256": sha256_of(out),
            "downloaded_at": dt.datetime.fromtimestamp(path.stat().st_mtime, dt.timezone.utc).isoformat(timespec="seconds"),
            "load": True, "note": "", "report": prefix, "kind": kind,
            "period_from": d1 if kind == "period" else None, "period_to": (d2 or d1) if kind == "period" else None,
            "as_of": d1 if kind == "snapshot" else None}
    out.with_name(out.name + ".meta.json").write_text(json.dumps(meta, indent=2, sort_keys=True), encoding="utf-8")
    return f"{path.name}\t{source}\t{out.name}\t{meta['as_of'] or ''}\t{len(rows)} rows"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m loader.normalise_amazon_api")
    ap.add_argument("what", choices=["inbox"]); ap.add_argument("raw_dir", type=Path); ap.add_argument("out_dir", type=Path)
    ap.add_argument("--log", type=Path)
    a = ap.parse_args(argv)
    lines, bad = [], 0
    for f in glob_nocase(a.raw_dir, "AMAZON_*.tsv"):                 # 2 Dec 2026 review: .TSV too on Linux
        try:
            line = convert_file(f, a.out_dir)
        except LayoutError as e:
            bad += 1
            print(f"REFUSED  {f.name}: {e}", file=sys.stderr)
            continue
        if line:
            lines.append(line)
    if a.log and lines:
        new = not a.log.exists()
        with open(a.log, "a", encoding="utf-8", newline="\n") as fh:
            if new:
                fh.write("amazon_file\tsource\toutput\tas_of\tnote\n")
            fh.write("\n".join(lines) + "\n")
    for l in lines:
        print(l)
    print(f"converted {sum(1 for l in lines if not l.endswith('skipped'))} Amazon file(s), refused {bad}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

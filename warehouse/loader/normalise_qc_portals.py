"""
Turns the quick-commerce portal downloads (30 Nov 2026) into the layouts of the existing loader contracts, so the normal
loader checks and loads them and the warehouse needs no new tables:

    python -m loader.normalise_qc_portals <kind> <portal file> <out_dir> [--log LOG.tsv]

  kind              portal file                                          -> contract
  blinkit-sales     PartnersBiz Sales Details (sales_csv-<id>.csv)       -> BLINKIT_SALES      (one row per day x city x item)
  blinkit-soh       PartnersBiz SOH Details (SOH_csv-<id>.csv)           -> BLINKIT_INVENTORY  (as of the file's created_at)
  instamart-soh     Instamart Supply Portal Stock On Hand bulk download  -> INSTAMART_INVENTORY (as of the download day)
  instamart-sales   Instamart Brand Portal Sales Summary (.xlsx)         -> INSTAMART_SALES

What it changes, and nothing else:
  * our SKU is added from loader/lookups/platform_item_sku.csv (built by loader.build_platform_item_lookup); an item id
    not in the lookup (or ambiguous there) is left without a SKU and listed in the log, never guessed;
  * Blinkit sales: the portal gives day x city x item totals with no order number, so 'Order Id' is the key
    PB|<date>|<city id>|<item id> (each newer download replaces the same keys), 'Order Status' is DELIVERED (the portal
    counts sold units only), MRP is per unit (the file's 'mrp' is the line total = qty x MRP); selling price and tax are
    not in the portal and stay empty;
  * Blinkit stock: backend_inv_qty -> Warehouse, frontend_inv_qty -> Darkstore, Total sellable = the two together;
  * columns the contracts do not have are dropped. Every other value is copied as it is.
A file whose header is not the expected one is refused, never guessed.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path

from openpyxl import Workbook, load_workbook

from loader.build_platform_item_lookup import read_lookup

HERE = Path(__file__).parent

EXPECTED = {
    "blinkit-sales": ["item_id", "item_name", "manufacturer_id", "manufacturer_name", "city_id", "city_name", "category",
                      "date", "qty_sold", "mrp"],
    "blinkit-soh": ["created_at", "backend_facility_name", "backend_facility_id", "item_id", "item_name",
                    "backend_inv_qty", "frontend_inv_qty"],
    "instamart-soh": ["StorageType", "FacilityName", "City", "SkuCode", "SkuDescription", "L1", "L2", "ShelfLifeDays",
                      "BusinessCategory", "DaysOnHand", "PotentialGmvLoss", "OpenPos", "OpenPoQuantity",
                      "WarehouseQtyAvailable"],
    "instamart-sales": ["BRAND", "ORDERED_DATE", "CITY", "AREA_NAME", "STORE_ID", "L1_CATEGORY", "L2_CATEGORY",
                        "L3_CATEGORY", "PRODUCT_NAME", "VARIANT", "ITEM_CODE", "COMBO", "COMBO_ITEM_CODE",
                        "COMBO_UNITS_SOLD", "BASE_MRP", "UNITS_SOLD", "GMV"],
}
SOURCE = {"blinkit-sales": "BLINKIT_SALES", "blinkit-soh": "BLINKIT_INVENTORY",
          "instamart-soh": "INSTAMART_INVENTORY", "instamart-sales": "INSTAMART_SALES"}
PLATFORM = {"blinkit-sales": "BLINKIT", "blinkit-soh": "BLINKIT", "instamart-soh": "INSTAMART", "instamart-sales": "INSTAMART"}


class LayoutError(ValueError):
    pass


def contract(source: str) -> dict:
    return json.loads((HERE / "contracts" / f"{source}.json").read_text(encoding="utf-8"))


def _num(v) -> float:
    return float(str(v).strip() or 0)


def _fmt(x: float):
    return int(x) if float(x).is_integer() else round(x, 2)


def read_rows(kind: str, path: Path) -> list[dict]:
    if kind == "instamart-sales":
        wb = load_workbook(path, read_only=True, data_only=True)
        try:
            if "Sales Report" not in wb.sheetnames:
                raise LayoutError("no 'Sales Report' sheet")
            rows = [list(r) for r in wb["Sales Report"].iter_rows(values_only=True)]
        finally:
            wb.close()
        head = [None if h is None else str(h).strip() for h in rows[0]]
        if head[0] is not None or head[1:] != EXPECTED[kind]:
            raise LayoutError(f"unexpected header {head}")
        return [dict(zip(head[1:], r[1:])) for r in rows[1:] if any(v not in (None, "") for v in r[1:])]
    with open(path, encoding="utf-8-sig", newline="") as f:
        r = csv.DictReader(f)
        if r.fieldnames != EXPECTED[kind]:
            raise LayoutError(f"unexpected header {r.fieldnames}")
        return list(r)


def convert(kind: str, rows: list[dict], lookup: dict) -> tuple[list[dict], str | None, list[str]]:
    """-> records keyed by contract header, the as-of date (stock files) and the item ids left without a SKU."""
    platform, missing = PLATFORM[kind], set()

    def sku(item):
        hit = lookup.get((platform, str(item).strip()))
        if not hit or not hit["sku_code"]:
            missing.add(str(item).strip())
            return None
        return hit["sku_code"]

    out, as_of = [], None
    if kind == "blinkit-sales":
        for r in rows:
            q, line_mrp = _num(r["qty_sold"]), _num(r["mrp"])
            out.append({"Order Id": f"PB|{r['date']}|{r['city_id']}|{r['item_id']}", "Order Date": r["date"],
                        "Item Id": r["item_id"], "ELLE SKU": sku(r["item_id"]), "Product Name": r["item_name"],
                        "Brand Name": r["manufacturer_name"], "Business Category": r["category"],
                        "Supply City": r["city_name"], "Order Status": "DELIVERED", "Quantity": _fmt(q),
                        "MRP (Rs)": _fmt(line_mrp / q) if q else None})
    elif kind == "blinkit-soh":
        dates = {r["created_at"][:10] for r in rows}
        if len(dates) != 1:
            raise LayoutError(f"stock file holds {len(dates)} dates: {sorted(dates)}")
        as_of = dates.pop()
        for r in rows:
            b, fr = _num(r["backend_inv_qty"]), _num(r["frontend_inv_qty"])
            out.append({"Item ID": r["item_id"], "SKU": sku(r["item_id"]), "Item Name": r["item_name"],
                        "Warehouse Facility ID": r["backend_facility_id"],
                        "Warehouse Facility Name": r["backend_facility_name"],
                        "Warehouse": _fmt(b), "Darkstore": _fmt(fr), "Total sellable": _fmt(b + fr)})
    elif kind == "instamart-soh":
        for r in rows:
            out.append({"FacilityName": r["FacilityName"], "City": r["City"], "SkuCode": r["SkuCode"],
                        "Elle SKU": sku(r["SkuCode"]), "SkuDescription": r["SkuDescription"], "L1": r["L1"],
                        "L2": r["L2"], "WarehouseQtyAvailable": _fmt(_num(r["WarehouseQtyAvailable"]))})
    else:
        for r in rows:
            rec = dict(r)
            rec["Elle SKU"] = sku(r["ITEM_CODE"])
            out.append(rec)
    return out, as_of, sorted(missing)


def write(kind: str, records: list[dict], out_path: Path) -> Path:
    c = contract(SOURCE[kind])
    headers = [x["header"] for x in c["columns"]]
    counter = any(u.get("rule") == "row_counter" for u in c.get("unnamed_columns", []))
    filler = {u["position"]: u["values"][0] for u in c.get("unnamed_columns", []) if u.get("rule") == "values_in"}
    sheet = c["sheet"].get("name") or "ItemInventory_1"
    wb = Workbook(); ws = wb.active; ws.title = sheet

    def line(values: list) -> list:
        for pos in sorted(filler):
            values.insert(pos, None)
        return values

    ws.append(([None] if counter else []) + line(list(headers)))
    for n, rec in enumerate(records):
        vals = [rec.get(h) for h in headers]
        vals = line(vals)
        for pos, v in filler.items():
            vals[pos] = v
        ws.append(([n] if counter else []) + vals)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out_path)
    _reproducible(out_path)
    return out_path


FIXED_TIME = (1980, 1, 1, 0, 0, 0)


def _reproducible(path: Path) -> None:
    """Make the saved .xlsx depend only on its content: openpyxl writes the save time into docProps/core.xml and into
    every zip entry, so converting the same portal file twice gave two sha256s and loader.inbox_sync filed (and the
    loader loaded) it twice. 2 Dec 2026 review B5: with fixed times a same-day rerun gives the same bytes, and
    inbox_sync skips it as already in the manifest."""
    import zipfile
    stamp = "%04d-%02d-%02dT%02d:%02d:%02dZ" % FIXED_TIME
    with zipfile.ZipFile(path) as z:
        parts = [(i, z.read(i.filename)) for i in z.infolist()]
    tmp = path.with_name(path.name + ".tmp")
    with zipfile.ZipFile(tmp, "w") as z:
        for info, data in parts:
            if info.filename == "docProps/core.xml":
                data = re.sub(rb"(<dcterms:(?:created|modified)[^>]*>)[^<]*(</dcterms:)", rb"\g<1>" + stamp.encode() + rb"\g<2>", data)
            z.writestr(zipfile.ZipInfo(info.filename, date_time=FIXED_TIME), data, compress_type=info.compress_type)
    os.replace(tmp, path)


IST = dt.timezone(dt.timedelta(hours=5, minutes=30))     # India has no daylight saving: a fixed offset is exact


def india_today() -> dt.date:
    """Today in India, whatever the computer's timezone. 2 Dec 2026 review (Batch C, as app finding A1): the stock date of
    an Instamart file without a date and the default date in output names used the local date, so on a UTC server
    between 00:00 and 05:30 IST they fell a day early."""
    return dt.datetime.now(IST).date()


def out_name(kind: str, records: list[dict], as_of: str | None, default_as_of: str) -> str:
    src = SOURCE[kind]
    if kind == "blinkit-sales":
        ds = sorted(r["Order Date"] for r in records)
        return f"{src}__PB_{ds[0]}_{ds[-1]}.xlsx"
    if kind == "instamart-sales":
        ds = sorted(r["ORDERED_DATE"].date().isoformat() if isinstance(r["ORDERED_DATE"], dt.datetime) else str(r["ORDERED_DATE"])[:10]
                    for r in records)
        return f"{src}__BP_{ds[0]}_{ds[-1]}.xlsx"
    return f"{src}__{as_of or default_as_of}.xlsx"


# raw file names written by expand-data-sync's sync.portals -> kind
PREFIX = {"BLINKIT_PB_SALES__": "blinkit-sales", "BLINKIT_PB_SOH__": "blinkit-soh",
          "INSTAMART_SP_SOH__": "instamart-soh", "INSTAMART_BP_SALES__": "instamart-sales"}


def sha256_of(p: Path) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def sidecar(path: Path, kind: str, records: list[dict], as_of: str | None, downloaded_at: str) -> None:
    """The .meta.json loader.inbox_sync files by (same fields the Expand export writes; origin = portals)."""
    meta = {"source": SOURCE[kind], "origin": "portals", "original_name": path.name, "sha256": sha256_of(path),
            "downloaded_at": downloaded_at, "load": True, "note": "", "report": kind,
            "period_from": None, "period_to": None, "as_of": None}
    if kind in ("blinkit-sales", "instamart-sales"):
        m = re.search(r"_(\d{4}-\d{2}-\d{2})_(\d{4}-\d{2}-\d{2})\.xlsx$", path.name)
        meta.update(kind="period", period_from=m[1], period_to=m[2])
    else:
        meta.update(kind="snapshot", as_of=as_of)
    path.with_name(path.name + ".meta.json").write_text(json.dumps(meta, indent=2, sort_keys=True), encoding="utf-8")


def convert_file(kind: str, file: Path, out_dir: Path, as_of: str | None, with_sidecar: bool) -> str:
    rows = read_rows(kind, file)
    if not rows:
        raise LayoutError("no data rows")
    records, file_as_of, missing = convert(kind, rows, read_lookup())
    if kind == "instamart-soh":
        file_as_of = as_of or india_today().isoformat()
    path = write(kind, records, out_dir / out_name(kind, records, file_as_of, india_today().isoformat()))
    if with_sidecar:
        stamp = dt.datetime.fromtimestamp(file.stat().st_mtime, dt.timezone.utc).isoformat(timespec="seconds")
        sidecar(path, kind, records, file_as_of, stamp)
    note = f"{len(records)} rows; " + (f"no SKU for item id(s) {', '.join(missing)}" if missing else "every item has a SKU")
    return f"{file.name}\t{kind}\t{path.name}\t{file_as_of or ''}\t{note}"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m loader.normalise_qc_portals",
                                 epilog="kind 'inbox': convert every portal file in <file> (a folder) and write sidecars")
    ap.add_argument("kind", choices=sorted(EXPECTED) + ["inbox"]); ap.add_argument("file", type=Path); ap.add_argument("out_dir", type=Path)
    ap.add_argument("--as-of", help="stock date for instamart-soh (default: the date in its file name, else today)")
    ap.add_argument("--sidecar", action="store_true", help="write the .meta.json loader.inbox_sync needs")
    ap.add_argument("--log", type=Path)
    a = ap.parse_args(argv)
    jobs = []
    if a.kind == "inbox":
        for f in sorted(a.file.iterdir()):
            kind = next((k for p, k in PREFIX.items() if f.name.startswith(p)), None)
            if kind:
                m = re.search(r"__(\d{4}-\d{2}-\d{2})\.csv$", f.name)
                jobs.append((kind, f, a.as_of or (m[1] if m else None), True))
    else:
        jobs.append((a.kind, a.file, a.as_of, a.sidecar))
    lines, bad = [], 0
    for kind, f, as_of, side in jobs:
        try:
            lines.append(convert_file(kind, f, a.out_dir, as_of, side))
        except LayoutError as e:
            bad += 1
            print(f"REFUSED  {f.name}: {e}", file=sys.stderr)
        except Exception as e:      # 2 Dec 2026 review B5: any other failure (a damaged .xlsx, a value that is not a
            bad += 1                # number, a bad encoding) stops this file only; the others still convert
            print(f"FAILED   {f.name}: {type(e).__name__}: {e}", file=sys.stderr)
    if a.log and lines:
        new = not a.log.exists()
        with open(a.log, "a", encoding="utf-8", newline="\n") as fh:
            if new:
                fh.write("portal_file\tkind\toutput\tas_of\tnote\n")
            fh.write("\n".join(lines) + "\n")
    for l in lines:
        print(l)
    if a.kind == "inbox":
        print(f"converted {len(lines)} portal file(s), refused or failed {bad}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

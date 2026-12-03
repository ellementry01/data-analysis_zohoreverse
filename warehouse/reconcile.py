"""
Independent reconciliation: totals computed straight from the export files with pandas (no warehouse code), compared with
the warehouse after a transform run. Prints one line per check and exits 1 if any check differs.

    python reconcile.py <exports_dir>           (DW_DATABASE selects the database, default the one in .env)
    python reconcile.py <exports_dir> --files-window

--files-window (the server, 3 Dec 2026: it holds the loaded warehouse but only its own last 90 days of downloads):
each check compares only the business dates its files cover (earliest to latest date of the compared rows), and a
source with no files is SKIP (not counted) instead of DIFF. Without the flag nothing changes.

Rules applied here are the documented ones, written independently of the SQL:
  retail value excl. GST = PRODDOCVALUE (BR-002); domestic = Taxable (BR-003); only lines with quantity > 0 and a value >= 0;
  business dates within the period setting (BR-020); returns dated by RETURNDATE (retail) / BILLDATE (domestic, BR-023);
  Blinkit counts DELIVERED only (BR-018); dispatch counted per outbound delivery.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pandas as pd

from loader.manifest_order import files_of

HERE = Path(__file__).resolve().parent


def sql(q: str) -> list[list[str]]:
    p = subprocess.run([sys.executable, str(HERE / "dw.py"), "psql", "-At", "-F", "\t", "-c", q], capture_output=True, text=True)
    if p.returncode:
        sys.exit(p.stderr)
    return [l.split("\t") for l in p.stdout.strip().splitlines() if l]


def one(q: str) -> str | None:
    """The first value of the first row, or None when the query gives no row or NULL (psql -At prints NULL as an empty
    line, which sql() drops). 2 Dec 2026 review B6: indexing sql(q)[0][0] crashed reconcile instead of printing DIFF."""
    rows = sql(q)
    return rows[0][0] if rows and rows[0] and rows[0][0] != "" else None


def files(exports: Path, source: str) -> list[Path]:
    # 2 Dec 2026 review: oldest first in exactly the order load_manifest.py loads them (one shared helper, the only warehouse
    # code used here), so the "latest file" below is the one with the highest batch_id in staging
    return files_of(exports, source)


def num(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s.astype(str).str.replace(",", "").str.strip(), errors="coerce")


def stack(paths: list[Path], read) -> pd.DataFrame | None:
    """Every file of a source, oldest first, with its position in `_file`; None when the source has no files (2 Dec 2026
    review, Batch C: pd.concat of nothing crashed reconcile; the caller now prints DIFF lines instead)."""
    frames = [read(f).assign(_file=n) for n, f in enumerate(paths)]
    return pd.concat(frames, ignore_index=True) if frames else None


def latest_file_rows(d: pd.DataFrame, keys: list) -> pd.DataFrame:
    """The rows of the latest file per key, as staging's max(batch_id) OVER (PARTITION BY btrim(key)). Keys are compared
    trimmed; an empty cell (NULL in raw) and a whitespace-only one ('' after btrim) are each a group of their own, as in
    SQL. 2 Dec 2026 review, Batch C: groupby dropped rows whose key was blank (the warehouse keeps them), and dispatch
    collapsed every blank delivery number into one row and compared numbers untrimmed."""
    keys = [k.str.strip() if k.dtype == object else k for k in keys]
    return d[d["_file"] == d.groupby(keys, dropna=False)["_file"].transform("max")]


def _show(v) -> str:
    return f"{'(no value)':>18s}" if v is None or pd.isna(v) else f"{float(v):>18,.2f}"


def compare(name: str, ours, theirs, tol: float = 0.01) -> bool:
    """Print one OK/DIFF line. A side with no value (no row, NULL, NaN) is a DIFF, never a crash (review B6)."""
    missing = any(v is None or pd.isna(v) for v in (ours, theirs))
    ok = not missing and abs(float(ours) - float(theirs)) <= tol
    print(f"{'OK  ' if ok else 'DIFF'} {name:58s} files {_show(ours)}   warehouse {_show(theirs)}")
    return ok


def window(on: bool, dates: pd.Series, col: str) -> str:
    """--files-window: an SQL condition keeping the dates the compared rows cover, on the date_key column `col`.
    Without the flag: "" (the query is unchanged)."""
    if not on:
        return ""
    d = pd.to_datetime(dates, errors="coerce").dropna()
    if d.empty:
        return " AND false"
    lo, hi = d.min().date().isoformat(), d.max().date().isoformat()
    return f" AND {col} IN (SELECT date_key FROM core.dim_date WHERE calendar_date BETWEEN '{lo}' AND '{hi}')"


def main(exports: Path, files_window: bool = False) -> int:
    # the period of the last successful build (the setting may say 'yesterday': the build recorded the date it used)
    run = sql("SELECT period_start, period_end FROM meta.transform_run WHERE status = 'SUCCEEDED' "
              "ORDER BY transform_run_id DESC LIMIT 1")
    if not run:
        print("DIFF no successful transform run in meta.transform_run: nothing to reconcile")
        return 1
    start, end = [pd.Timestamp(v) for v in run[0]]
    inside = lambda d: (d >= start) & (d <= end + pd.Timedelta(days=1) - pd.Timedelta(seconds=1))
    checks = []

    def check(name, ours, theirs, tol=0.01):
        checks.append(compare(name, ours, theirs, tol))

    def no_files(source, names):
        for name in names:
            if files_window:                 # the server keeps no history: nothing to compare, not a difference
                print(f"SKIP {name:58s} no {source} files here")
            else:
                print(f"DIFF {name:58s} no {source} files in the manifest")
                checks.append(False)

    # ---- sales: re-exports overlap by bill number; the latest file per bill wins, as in staging. A bill is its number
    # within a financial year (the ERP restarts numbering every April), so the key includes the financial year.
    def lines(source, date_col, value_col, qty_col, key="BILLNUM"):
        d = stack(files(exports, source), lambda f: pd.read_excel(f, sheet_name="Sheet1", dtype=str))
        if d is None:
            return None
        d["_date"] = pd.to_datetime(d[date_col], errors="coerce")
        d["_fy"] = (d["_date"] - pd.DateOffset(months=3)).dt.year.fillna(0)
        d = latest_file_rows(d, [d[key], d["_fy"]]).copy()
        d["_v"] = num(d[value_col]); d["_q"] = num(d[qty_col])
        return d[inside(d["_date"]) & (d["_q"] > 0)]

    r = lines("ERP_RETAIL_SALES", "BILLDATE", "PRODDOCVALUE", "PRODCONTACTQTY")
    if r is None:
        no_files("ERP_RETAIL_SALES", ["retail invoice lines in period", "retail invoices excl. GST (PRODDOCVALUE >= 0)"])
    else:
        w_r = window(files_window, r["_date"], "bill_date_key")
        check("retail invoice lines in period", len(r), one("SELECT count(*) FROM core.fact_sales_line WHERE source_name = 'ERP_RETAIL_SALES'" + w_r), 0)
        check("retail invoices excl. GST (PRODDOCVALUE >= 0)", r.loc[r["_v"] >= 0, "_v"].sum(),
              one("SELECT sum(net_sales_amount) FROM core.fact_sales_line WHERE source_name = 'ERP_RETAIL_SALES' AND net_amount_method = 'SOURCE'" + w_r))
    d = lines("ERP_DOMESTIC_SALES", "BILLDATETIME", "Taxable", "Quantity")
    if d is None:
        no_files("ERP_DOMESTIC_SALES", ["domestic invoice lines in period", "domestic invoices excl. GST (Taxable >= 0)"])
    else:
        w_d = window(files_window, d["_date"], "bill_date_key")
        check("domestic invoice lines in period", len(d), one("SELECT count(*) FROM core.fact_sales_line WHERE source_name = 'ERP_DOMESTIC_SALES'" + w_d), 0)
        check("domestic invoices excl. GST (Taxable >= 0)", d.loc[d["_v"] >= 0, "_v"].sum(),
              one("SELECT sum(net_sales_amount) FROM core.fact_sales_line WHERE source_name = 'ERP_DOMESTIC_SALES' AND net_amount_method = 'SOURCE'" + w_d))
    rr = lines("ERP_RETAIL_RETURN", "RETURNDATE", "PRODDOCVALUE", "PRODCONTACTQTY", key="RETURNNUM")
    if rr is None:
        no_files("ERP_RETAIL_RETURN", ["retail return lines in period", "retail returns excl. GST"])
    else:
        w_rr = window(files_window, rr["_date"], "return_date_key")
        check("retail return lines in period", len(rr), one("SELECT count(*) FROM core.fact_return_line WHERE source_name = 'ERP_RETAIL_RETURN'" + w_rr), 0)
        check("retail returns excl. GST", rr.loc[rr["_v"] >= 0, "_v"].sum(),
              one("SELECT sum(net_return_amount) FROM core.fact_return_line WHERE source_name = 'ERP_RETAIL_RETURN' AND net_amount_method = 'SOURCE'" + w_rr))

    # ---- monthly retail invoices (what a sales chart shows)
    if r is not None:
        wh = dict((m, float(v)) for m, v in sql(
            "SELECT to_char(d.month_start_date, 'YYYY-MM'), sum(s.net_sales_amount) FROM core.fact_sales_line s "
            "JOIN core.dim_date d ON d.date_key = s.bill_date_key WHERE s.source_name = 'ERP_RETAIL_SALES' AND s.net_amount_method = 'SOURCE'"
            + window(files_window, r["_date"], "s.bill_date_key") + " GROUP BY 1"))
        pos = r[r["_v"] >= 0]
        for m, v in pos.groupby(pos["_date"].dt.strftime("%Y-%m"))["_v"].sum().items():
            check(f"retail invoices excl. GST, {m}", v, wh.get(m, 0))

    # ---- dispatch: the latest file per (trimmed) delivery number wins, as in staging
    w = stack(files(exports, "WMS_DISPATCH"), lambda f: pd.read_excel(f, dtype={"Outbound Delivery No": str}))
    if w is None:
        no_files("WMS_DISPATCH", ["dispatch deliveries in period", "dispatch RTO deliveries"])
    else:
        w = latest_file_rows(w, [w["Outbound Delivery No"]])
        w = w[inside(pd.to_datetime(w["Order Date"]))]
        w_w = window(files_window, w["Order Date"], "order_date_key")
        check("dispatch deliveries in period", len(w), one("SELECT count(*) FROM core.fact_shipment WHERE true" + w_w), 0)
        check("dispatch RTO deliveries", w["Status"].isin(["RTO Delivered", "isRTOInitiated"]).sum(),
              one("SELECT count(*) FROM core.fact_shipment WHERE is_rto" + w_w), 0)

    # ---- platform sell-out (demand). The daily portal files overlap (30 Nov 2026: Blinkit's last 7 days, Instamart's month so
    # far), so, as in staging, the latest file wins: per order day for Instamart, per order and item for Blinkit.
    i = stack(files(exports, "INSTAMART_SALES"), lambda f: pd.read_excel(f, sheet_name="Sales Report"))
    if i is None:
        no_files("INSTAMART_SALES", ["Instamart units sold in period"])
    else:
        i["_day"] = pd.to_datetime(i["ORDERED_DATE"])
        i = i[i["_file"] == i.groupby(i["_day"].dt.date)["_file"].transform("max")]
        i = i[inside(i["_day"]) & i["STORE_ID"].notna()]
        check("Instamart units sold in period", num(i["UNITS_SOLD"]).sum(),
              one("SELECT coalesce(sum(units_sold), 0) FROM core.fact_partner_sellout WHERE source_name = 'INSTAMART_SALES'"
                  + window(files_window, i["_day"], "order_date_key")))
    b = stack(files(exports, "BLINKIT_SALES"), lambda f: pd.read_excel(f, sheet_name="Sheet1", dtype=str))
    if b is None:
        no_files("BLINKIT_SALES", ["Blinkit delivered units in period"])
    else:
        b = latest_file_rows(b, [b["Order Id"], b["Item Id"]])
        b = b[inside(pd.to_datetime(b["Order Date"])) & (b["Order Status"].str.upper().str.strip() == "DELIVERED")]
        check("Blinkit delivered units in period", num(b["Quantity"]).sum(),
              one("SELECT coalesce(sum(units_sold), 0) FROM core.fact_partner_sellout WHERE source_name = 'BLINKIT_SALES'"
                  + window(files_window, b["Order Date"], "order_date_key")))

    print(f"\n{sum(checks)} of {len(checks)} checks agree")
    return 0 if all(checks) else 1


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--files-window"]
    if len(args) != 1:
        sys.exit("usage: python reconcile.py <exports_dir> [--files-window]")
    sys.exit(main(Path(args[0]), files_window="--files-window" in sys.argv[1:]))

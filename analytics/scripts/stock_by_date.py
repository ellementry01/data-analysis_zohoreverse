"""
Schema 2.32 (owner, 3 Dec 2026): the Stock dashboard shows the stock date, lets a past stock day be picked, and filters
by stock group (Warehouse, Own stores, Amazon FBA, Franchise stores, Shoppers Stop, Blinkit, Instamart) instead of
single locations. Blinkit and Instamart come from the platforms' own reports (owner's choice).

    python scripts/stock_by_date.py [--base http://localhost:8000] [--workspace 34] [--dry-run]

1. Imports mart.v_stock_by_date as dataset stock_by_date (or syncs it when already there).
2. Metrics on it: stock_value_cost_on_day, stock_units_on_day, stock_units_no_cost_on_day (plain sums: the widgets pick
   one day) and stock_value_cost_by_day (semi-additive over stock_date, for the month-end trend).
3. Edits the Stock dashboard IN PLACE (PUT per widget, same ids; never rebuilt): every widget reads stock_by_date; the
   tiles carry "is_latest = true" (each source's newest day) which the dashboard's Stock date filter replaces; the
   tiles keep their own "stock_group = Warehouse", which the Stock group filter replaces ("follow the filter"); titles
   name the group through {group|Warehouse}. Dashboard filters: Stock date, Stock group, Category.
Prints each widget's number before and after. Re-runnable. Sign-in as build_executive_dashboards.py.
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from build_executive_dashboards import DASHBOARD_META, _headers  # noqa: E402

SRC = "From ellementry_dw mart (schema 2.32)"
DS = "stock_by_date"
OLD, OLD_DAILY = "stock_position_latest.", "stock_position_daily."
FIELD_RENAME = {"stock_category": "stock_group", "location": "location_label"}
METRIC_SWAP = {"stock_value_cost": "stock_value_cost_on_day", "stock_on_hand": "stock_units_on_day",
               "stock_units_no_cost": "stock_units_no_cost_on_day", "stock_value_cost_history": "stock_value_cost_by_day"}
LATEST = {"field": f"{DS}.is_latest", "op": "eq", "value": True}
G = "{group|Warehouse}"
TITLES = {
    "Warehouse stock value at cost": f"{G} stock value at cost",
    "Warehouse units on hand": f"{G} units on hand",
    "Products in the warehouse": f"Products in stock: {G}",
    "Continued warehouse stock at cost": f"Continued stock at cost: {G}",
    "Discontinued warehouse stock at cost": f"Discontinued stock at cost: {G}",
    "Warehouse units with no cost": f"Units with no cost: {G}",
    "Stock value by category (warehouse, stores, Amazon FBA, quick commerce, franchise, shop-in-shop)":
        "Stock value by stock group (Blinkit and Instamart: the platforms' own stock)",
    "Warehouse: continued vs discontinued (value at cost)": f"{G}: continued vs discontinued (value at cost)",
    "Warehouse stock value by product category": f"{G} stock value by product category",
    "Stock by location, every category": "Stock by location, every group",
    "Top 20 products by warehouse stock value": f"Top 20 products by {G} stock value",
    "Warehouse stock value at cost, month-end (at today's unit cost)": f"{G} stock value at cost, month-end (at today's unit cost)",
}
HISTORY = "Warehouse stock value at cost, month-end (at today's unit cost)"
FILTERS = [
    {"id": "day", "type": "as_of", "label": "Stock date", "field": f"{DS}.stock_date", "value": None},
    {"id": "group", "type": "values", "label": "Stock group", "field": f"{DS}.stock_group", "value": [], "missing_note": True},
    {"id": "category", "type": "values", "label": "Category", "field": f"{DS}.category_label", "value": []},
]
METRICS = [
    {"name": "stock_value_cost_on_day", "label": "Stock value at cost (stock day)", "expression": "SUM(stock_value_cost)",
     "time_column": "stock_date", "semi_additive": False, "format": "currency", "higher_is_better": True,
     "synonyms": ["stock value on a date", "stock value by group"],
     "description": SRC + ". Units on hand x today's unit cost (ERP item master, excl. GST) on one stock day, by stock group. "
                          "Pick one day (is_latest or stock_date); 'stock value' alone means the Warehouse group. Blinkit and "
                          "Instamart are the platforms' own stock, never part of ours."},
    {"name": "stock_units_on_day", "label": "Units on hand (stock day)", "expression": "SUM(on_hand_qty)",
     "time_column": "stock_date", "semi_additive": False, "format": "number", "higher_is_better": True,
     "synonyms": ["units on a date"], "description": SRC + ". Units on hand on one stock day, by stock group."},
    {"name": "stock_units_no_cost_on_day", "label": "Units with no cost (stock day)",
     "expression": "SUM(CASE WHEN cost_status = 'Cost missing' THEN on_hand_qty ELSE 0 END)",
     "time_column": "stock_date", "semi_additive": False, "format": "number", "higher_is_better": False,
     "synonyms": [], "description": SRC + ". Units whose item has no cost in the ERP item master, so left out of the value."},
    {"name": "stock_value_cost_by_day", "label": "Stock value at cost (trend of stock days)", "expression": "SUM(stock_value_cost)",
     "time_column": "stock_date", "semi_additive": True, "format": "currency", "higher_is_better": True,
     "synonyms": ["stock trend by group"],
     "description": SRC + ". Stock at cost on each recorded stock day at today's unit cost; by month it takes the last "
                          "recorded day of the month. Franchise from 1 Dec 2026, Blinkit and Instamart from late Nov 2026."},
]


def new_field(f: str) -> str:
    for old in (OLD, OLD_DAILY):
        if f.startswith(old):
            col = f[len(old):]
            return f"{DS}.{FIELD_RENAME.get(col, col)}"
    return f


def new_spec(spec: dict, history: bool) -> dict:
    s = copy.deepcopy(spec)
    for d in s.get("dimensions", []):
        d["field"] = new_field(d["field"])
    for m in s.get("measures", []):
        if m.get("metric") in METRIC_SWAP:
            m["metric"] = METRIC_SWAP[m["metric"]]
        if m.get("field"):
            m["field"] = new_field(m["field"])
    for x in s.get("sort", []):
        x["field"] = new_field(x["field"])
    f = [dict(x, field=new_field(x["field"])) for x in s.get("filters", []) if x.get("field") != LATEST["field"]]
    s["filters"] = f if history else f + [LATEST]
    return s


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:8000"); ap.add_argument("--workspace", type=int, default=34)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    base = f"{a.base}/api/workspaces/{a.workspace}"

    def call(method, path, body=None):
        req = urllib.request.Request(base + path, method=method, headers=_headers(),
                                     data=json.dumps(body).encode() if body is not None else None)
        try:
            with urllib.request.urlopen(req, timeout=600) as r:
                return r.status, json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode(errors="replace")[:400]
        except (urllib.error.URLError, OSError) as e:
            return 0, f"no answer from {a.base} ({e})"

    problems = 0
    datasets = {d["slug"]: d for d in call("GET", "/datasets")[1]}
    if a.dry_run:
        print(f"would {'sync' if DS in datasets else 'import'} {DS}")
    elif DS in datasets:
        s, r = call("POST", f"/datasets/{datasets[DS]['id']}/sync")
        print(f"sync {DS}: {'OK ' + str(r['dataset']['row_count']) + ' rows' if s == 200 else f'FAILED {s} {r}'}"); problems += s != 200
    else:
        conn = next(c for c in call("GET", "/connectors")[1] if c["name"].startswith("ellementry_dw"))
        s, r = call("POST", f"/connectors/{conn['id']}/import",
                    {"tables": [{"schema": "mart", "table": "v_stock_by_date", "name": DS}], "refresh_minutes": 60})
        print(f"import {DS}: {'OK' if s == 201 else f'FAILED {s} {r}'}"); problems += s != 201
        datasets = {d["slug"]: d for d in call("GET", "/datasets")[1]}
    if a.dry_run and DS not in datasets:
        print("(dry run stops here: the dataset is not there yet)"); return 0

    metrics = {x["name"]: x for x in call("GET", "/metrics")[1]}
    for w in METRICS:
        body = {"kind": "simple", "filters": [], "dataset_id": datasets[DS]["id"]} | w
        if a.dry_run:
            print(f"would {'update' if w['name'] in metrics else 'add'} metric {w['name']}"); continue
        s, r = (call("PUT", f"/metrics/{metrics[w['name']]['id']}", body) if w["name"] in metrics else call("POST", "/metrics", body))
        ok = s in (200, 201)
        print(f"metric {w['name']}: {'OK' if ok else f'FAILED {s} {r}'}"); problems += not ok

    key = DASHBOARD_META["Stock"][0]
    b = next((x for x in call("GET", "/dashboards")[1] if x.get("key") == key), None)
    if not b:
        print(f"MISSING the Stock dashboard (key '{key}')"); return 1
    s, d = call("GET", f"/dashboards/{b['id']}")

    def number(w):
        s, r = call("POST", f"/dashboards/{b['id']}/widgets/{w['id']}/data", {"filters": []})
        if s != 200:
            return f"ERROR {s}"
        rows = r["rows"]
        if w["chart_type"] == "kpi":
            return rows[0][0] if rows else None
        mi = next(i for i, c in enumerate(r["columns"]) if c.get("role") == "measure")
        return f"{len(rows)} rows, total {round(sum(x[mi] or 0 for x in rows))}" + (f", last {rows[-1][mi]:.0f}" if w["chart_type"] == "line" and rows else "")

    before = {w["id"]: number(w) for w in d["widgets"]}
    by_title = {w["title"]: w for w in d["widgets"]}
    for old, title in TITLES.items():
        w = by_title.get(old) or by_title.get(title)
        if not w:
            print(f"MISSING widget '{old}'"); problems += 1; continue
        spec = new_spec(w["spec"], history=(old == HISTORY))
        opts = copy.deepcopy(w.get("options") or {})
        if opts.get("drill_path"):
            opts["drill_path"] = [new_field(x) for x in opts["drill_path"]]
        if w["title"] == title and spec == w["spec"] and opts == (w.get("options") or {}):
            print(f"ok (already done)  {w['id']} {title}"); continue
        print(f"{'would update' if a.dry_run else 'update'}  {w['id']} {w['title']} -> {title}")
        if a.dry_run:
            continue
        s, r = call("PUT", f"/dashboards/{b['id']}/widgets/{w['id']}",
                    {"title": title, "chart_type": w["chart_type"], "spec": spec, "options": opts, "layout": w.get("layout")})
        if s != 200:
            print(f"   FAILED {s}: {r}"); problems += 1
    if a.dry_run:
        print("would set filters:", json.dumps(FILTERS)); return 0
    s, r = call("PUT", f"/dashboards/{b['id']}", {"name": d["name"], "description": d["description"], "filters": FILTERS,
                                                   "is_template": d.get("is_template", False)})
    print(f"filters: {'OK' if s == 200 else f'FAILED {s} {r}'}"); problems += s != 200

    s, d = call("GET", f"/dashboards/{b['id']}")
    print("\nwidget | before | after (newest day, no filter picked)")
    for w in sorted(d["widgets"], key=lambda x: x["id"]):
        print(f"{w['id']} {w['title'][:60]:60} | {before.get(w['id'])} | {number(w)}")
    print(f"done, {problems} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

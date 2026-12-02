"""
Schema 2.30 (owner, 2 Dec 2026): "stock value" means the warehouse only; every other stock is shown under its own
category (stock_category: Warehouse, Own stores, Amazon FBA, Quick commerce, Franchise stores, Shoppers Stop
(shop-in-shop), Other). Edits the EXISTING widgets of the Stock dashboard and the Executive overview's stock tile in
place (PUT per widget). It never rebuilds a dashboard, and touches only the widgets named below. Re-runnable.

    python scripts/stock_warehouse_only.py [--base http://localhost:8000] [--workspace 34] [--dry-run]

Run after configure_warehouse_workspace.py has synced stock_position_latest / stock_position_daily (stock_category).
Dashboards are found by key (build_executive_dashboards.DASHBOARD_META), not by name. Every call is checked: a failed
widget is reported and the others still go ahead. Sign-in: the API token in ELLEMENTRY_API_TOKEN, as in
build_executive_dashboards.py. The exit code is 1 when anything failed or was not found.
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
# the dashboards' keys, and the same sign-in as build_executive_dashboards.py (Bearer <ELLEMENTRY_API_TOKEN>, never printed)
from build_executive_dashboards import DASHBOARD_META, _headers  # noqa: E402

OLD = {"field": "stock_position_latest.location_group", "op": "neq", "value": "At partners (no opening balance)"}
WAREHOUSE = {"field": "stock_position_latest.stock_category", "op": "eq", "value": "Warehouse"}
WAREHOUSE_DAILY = {"field": "stock_position_daily.stock_category", "op": "eq", "value": "Warehouse"}
CATEGORY = {"field": "stock_position_latest.stock_category", "label": "Stock category"}

# dashboard -> {current title (or already-renamed title): (new title, how)}; how = "warehouse" | "all" | "by_category" |
# "by_location" | "history"
PLAN = {
    "Executive overview": {
        "Stock value at cost (latest)": ("Warehouse stock value at cost (latest)", "warehouse"),
    },
    "Stock": {
        "Stock value at cost": ("Warehouse stock value at cost", "warehouse"),
        "Units on hand": ("Warehouse units on hand", "warehouse"),
        "Products in stock": ("Products in the warehouse", "warehouse"),
        "Continued stock at cost": ("Continued warehouse stock at cost", "warehouse"),
        "Discontinued stock at cost": ("Discontinued warehouse stock at cost", "warehouse"),
        "Units with no cost": ("Warehouse units with no cost", "warehouse"),
        "Stock value by location group": ("Stock value by category (warehouse, stores, Amazon FBA, quick commerce, franchise, "
                                          "shop-in-shop)", "by_category"),
        "Continued vs discontinued (value at cost)": ("Warehouse: continued vs discontinued (value at cost)", "warehouse"),
        "Stock value by category": ("Warehouse stock value by product category", "warehouse"),
        "Stock by location": ("Stock by location, every category", "by_location"),
        "Top 20 products by stock value": ("Top 20 products by warehouse stock value", "warehouse"),
        "Stock value at cost, month-end (at today's unit cost)": ("Warehouse stock value at cost, month-end (at today's unit cost)",
                                                                   "history"),
    },
}


def new_spec(spec: dict, how: str) -> dict:
    s = copy.deepcopy(spec)
    f = [x for x in s.get("filters", []) if not (x.get("field") == OLD["field"]) and x.get("field") != WAREHOUSE["field"]
         and x.get("field") != WAREHOUSE_DAILY["field"]]
    if how == "warehouse":
        f.insert(min(1, len(f)), WAREHOUSE)
    elif how == "history":
        f.append(WAREHOUSE_DAILY)
    elif how == "by_category":
        s["dimensions"] = [CATEGORY]
    elif how == "by_location":
        dims = [d for d in s.get("dimensions", []) if d.get("field") != CATEGORY["field"]]
        s["dimensions"] = [CATEGORY] + dims
    s["filters"] = f
    return s


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:8000"); ap.add_argument("--workspace", type=int, default=34)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    base = f"{a.base}/api/workspaces/{a.workspace}"

    def call(method, path, body=None):
        """(HTTP status, JSON body or a short text). Never raises for an HTTP error or a dropped connection (status 0)."""
        req = urllib.request.Request(base + path, method=method, headers=_headers(),
                                     data=json.dumps(body).encode() if body is not None else None)
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return r.status, json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode(errors="replace")[:400]
        except (urllib.error.URLError, OSError) as e:
            return 0, f"no answer from {a.base} ({e})"

    s, boards = call("GET", "/dashboards")
    if s in (401, 403):
        print(f"not signed in (HTTP {s}): set ELLEMENTRY_API_TOKEN to an API token (Administration -> API tokens)")
        return 1
    if s != 200:
        print("could not list dashboards:", s, boards); return 1
    problems = 0
    for name, plan in PLAN.items():
        key = DASHBOARD_META[name][0]
        b = next((x for x in boards if x.get("key") == key), None)
        if not b:
            print(f"MISSING dashboard {name} (no dashboard with the key '{key}')"); problems += 1; continue
        s, d = call("GET", f"/dashboards/{b['id']}")
        if s != 200:
            print(f"FAILED to read dashboard {name} ({b['id']}): {s} {d}; its widgets were not touched"); problems += 1; continue
        by_title = {w["title"]: w for w in d["widgets"]}
        for old_title, (title, how) in plan.items():
            w = by_title.get(old_title) or by_title.get(title)
            if not w:
                print(f"MISSING widget '{old_title}' on {name}"); problems += 1; continue
            spec = new_spec(w["spec"], how)
            if w["title"] == title and spec == w["spec"]:
                print(f"ok (already done)  {name}: {title}"); continue
            print(f"{'would update' if a.dry_run else 'update'}  {name}: {w['title']} -> {title}  [{how}]")
            if a.dry_run:
                continue
            body = {"title": title, "chart_type": w["chart_type"], "spec": spec, "options": w.get("options") or {},
                    "layout": w.get("layout")}
            s, r = call("PUT", f"/dashboards/{b['id']}/widgets/{w['id']}", body)
            if s != 200:
                print(f"   FAILED {s}: {r}"); problems += 1
    print(f"done, {problems} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

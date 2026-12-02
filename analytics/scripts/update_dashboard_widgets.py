"""
Updates the widgets of existing dashboards in place from the definitions in build_executive_dashboards.py, so the
dashboard ids (and any links shared with management) stay the same. build_executive_dashboards.py instead deletes and
recreates every dashboard, which changes the ids (the keys stay the same).

    python scripts/update_dashboard_widgets.py "Stock" "Fulfilment" [--base http://localhost:8000] [--workspace 34]
    python scripts/update_dashboard_widgets.py --meta-only --all     # only set each dashboard's key and domain

Dashboards are found by key (DASHBOARD_META) only, so a renamed or duplicated dashboard is never edited by mistake;
--meta-only alone falls back to the name, to give a dashboard its key (and only when exactly one has that name).
Widgets are matched by title; descriptions and filters are updated too. A renamed widget is found by its old title when build_executive_dashboards.RENAMED_FROM lists it. A widget whose title is new is not created here: run
build_executive_dashboards.py for that (and share the new ids). --meta-only changes nothing but the key and domain.

Nothing here deletes or rebuilds a dashboard. Every call is checked: a failed widget is reported and the others still
go ahead; a dashboard whose own update fails is skipped. Sign-in: the API token in ELLEMENTRY_API_TOKEN, as in
build_executive_dashboards.py. The exit code is 1 when anything failed or was not found.
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
# the same sign-in as build_executive_dashboards.py: Authorization: Bearer <ELLEMENTRY_API_TOKEN>, never printed
from build_executive_dashboards import DASHBOARD_META, DASHBOARDS, RENAMED_FROM, _headers  # noqa: E402


def detail(r) -> str:
    return str(r.get("detail") if isinstance(r, dict) and "detail" in r else r)[:300]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("names", nargs="*"); ap.add_argument("--all", action="store_true")
    ap.add_argument("--meta-only", action="store_true", help="only set key and domain; widgets, filters and text untouched")
    ap.add_argument("--base", default="http://localhost:8000"); ap.add_argument("--workspace", type=int, default=34)
    a = ap.parse_args()
    if not a.names and not a.all:
        ap.error("name the dashboards to update, or pass --all")
    unknown = [n for n in a.names if n not in DASHBOARD_META]
    if unknown:
        ap.error(f"unknown dashboard(s): {unknown}; the names are those in build_executive_dashboards.DASHBOARD_META")
    base = f"{a.base}/api/workspaces/{a.workspace}"

    def call(method, path, body=None):
        """(HTTP status, JSON body or a short text). Never raises for an HTTP error or a dropped connection (status 0)."""
        req = urllib.request.Request(base + path, method=method, headers=_headers(),
                                     data=json.dumps(body).encode() if body is not None else None)
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                return r.status, json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            raw = e.read() or b"null"
            try:
                return e.code, json.loads(raw)
            except ValueError:                    # a proxy or restart answers with HTML, not JSON
                return e.code, raw[:200].decode("utf-8", "replace")
        except (urllib.error.URLError, OSError) as e:
            return 0, f"no answer from {a.base} ({e})"

    s, live = call("GET", "/dashboards")
    if s in (401, 403):
        print(f"not signed in (HTTP {s}): set ELLEMENTRY_API_TOKEN to an API token (Administration -> API tokens)")
        return 1
    if s != 200:
        print(f"could not list the dashboards (HTTP {s}): {detail(live)}"); return 1
    by_key = {d["key"]: d["id"] for d in live if d.get("key")}
    by_name: dict[str, list[dict]] = {}
    for d in live:
        by_name.setdefault(d["name"], []).append(d)
    problems = 0
    for name, desc, filters, widgets in DASHBOARDS:
        if not a.all and name not in a.names:
            continue
        key, domain = DASHBOARD_META[name]
        did = by_key.get(key)
        if not did and a.meta_only:
            # only --meta-only may find a dashboard by name (to give it its key), and only the one dashboard with that name
            same = by_name.get(name, [])
            if len(same) == 1:
                did = same[0]["id"]
                print(f"{name}: found by name (dashboard {did}, key now '{same[0].get('key')}')")
            elif len(same) > 1:
                print(f"{name}: no dashboard has the key '{key}' and {len(same)} share the name; set the key by hand")
                problems += 1
                continue
        if not did:
            hint = "" if a.meta_only else " (set keys with --meta-only, or build it with build_executive_dashboards.py)"
            print(f"{name}: no dashboard with the key '{key}' on the live workspace{hint}"); problems += 1
            continue
        s, d = call("GET", f"/dashboards/{did}")
        if s != 200:
            print(f"{name}: could not read dashboard {did} (HTTP {s}): {detail(d)}; skipped"); problems += 1
            continue
        if a.meta_only:
            s, r = call("PUT", f"/dashboards/{did}", {"name": d["name"], "description": d["description"], "filters": d["filters"],
                                                      "is_template": d.get("is_template", False), "key": key, "domain": domain})
            if s != 200:
                print(f"{name}: FAILED to set key and domain on dashboard {did} (HTTP {s}): {detail(r)}"); problems += 1
            else:
                print(f"{name}: dashboard {did}, key {key}, domain {domain}")
            continue
        s, r = call("PUT", f"/dashboards/{did}", {"name": name, "description": desc, "is_template": d.get("is_template", False),
                                                  "filters": filters, "key": key, "domain": domain})
        if s != 200:
            # the widgets may rely on the new filters, so they are left as they are too
            print(f"{name}: FAILED to update dashboard {did} (HTTP {s}): {detail(r)}; its widgets were not touched")
            problems += 1
            continue
        by_title = {w["title"]: w for w in d["widgets"]}
        missing = failed = 0
        for title, ct, spec, _layout, options in widgets:
            w = by_title.get(title) or by_title.get(RENAMED_FROM.get((name, title)))   # renamed in place: found by its old title
            if not w:
                print(f"  {name} / {title}: not on the live dashboard (run build_executive_dashboards.py)"); missing += 1
                continue
            s, r = call("PUT", f"/dashboards/{did}/widgets/{w['id']}",
                        {"title": title, "chart_type": ct, "spec": spec, "layout": w["layout"], "options": options})
            if s != 200:
                print(f"  {name} / {title}: FAILED (HTTP {s}): {detail(r)}"); failed += 1
        problems += missing + failed
        extra = (f", {failed} failed" if failed else "") + (f", {missing} not found" if missing else "")
        print(f"{name}: dashboard {did} (key {key}), {len(widgets) - missing - failed} widgets updated{extra}")
    print(f"done, {problems} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

"""Runs every widget of every dashboard in a workspace; a widget with an error or 0 rows is a problem. Read-only.
Prints the stock widgets' values too. Used after every warehouse change (backup -> trial -> live -> re-sync -> this).

    python scripts/widget_check.py [--base http://localhost:8000] [--workspace 34]

With company sign-in on, set ELLEMENTRY_API_TOKEN (never printed). Exit code 1 when any widget has a problem."""
import json
import sys
import urllib.error
import urllib.request

import argparse
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_executive_dashboards import _headers  # noqa: E402

_ap = argparse.ArgumentParser()
_ap.add_argument("--base", default="http://localhost:8000")
_ap.add_argument("--workspace", type=int, default=34)
_a = _ap.parse_args()
BASE = f"{_a.base.rstrip('/')}/api/workspaces/{_a.workspace}"


def call(method, path, body=None):
    req = urllib.request.Request(BASE + path, method=method, headers=_headers(),
                                 data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(errors="replace")[:300]


s, boards = call("GET", "/dashboards")
problems, n = [], 0
for b in boards:
    s, d = call("GET", f"/dashboards/{b['id']}")
    for w in d["widgets"]:
        n += 1
        s, r = call("POST", f"/dashboards/{b['id']}/widgets/{w['id']}/data", {})
        rows = (r or {}).get("rows") if isinstance(r, dict) else None
        if s != 200:
            problems.append(f"{b['name']} / {w['title']}: HTTP {s} {r}")
        elif not rows:
            problems.append(f"{b['name']} / {w['title']}: 0 rows")
        if b["name"] in ("Stock", "Executive overview") and "stock" in w["title"].lower() and isinstance(rows, list):
            print(f"  {b['name']} / {w['title']}: {json.dumps(rows[:7], default=str)[:400]}")
print(f"{n} widgets, {len(problems)} problem(s)")
for p in problems:
    print("PROBLEM:", p)
sys.exit(1 if problems else 0)

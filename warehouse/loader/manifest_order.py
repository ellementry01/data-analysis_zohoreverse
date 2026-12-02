"""
The order files in exports/MANIFEST.tsv are loaded in, shared by load_manifest.py and reconcile.py (2 Dec 2026 review).

Staging keeps the newest file per bill / day with max(batch_id), so batch ids must follow the order the files were received.
MANIFEST.tsv has no received-date column, but loader/inbox_sync.py only ever appends rows as files arrive, so the row
position is the received order. Within a source:
  - period files (no as_of): manifest row order. Sorting by the path text (the old rule) put a re-export (__<sha8>) or a
    wider later export before an earlier, narrower one, so after a rebuild an older download could win.
  - snapshot / state / master files (as_of set): as_of date first, then manifest row order. Staging picks these by
    as_of_date and uses batch_id only to break ties within one as_of date (or, for some state files, newest batch wins),
    so loading them oldest as_of first keeps that right; only the tie-break changes from path text to received order.
Sources keep the given ORDER (product master first, and so on).
"""
from __future__ import annotations

import csv
from pathlib import Path


def read_manifest(exports: Path) -> list[dict]:
    with open(exports / "MANIFEST.tsv", encoding="utf-8") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def loadable(rows: list[dict]) -> list[dict]:
    return [r for r in rows if not r["file"].startswith("_originals/")]   # as received, not loadable


def load_order(rows: list[dict], order: list[str] | None = None) -> list[dict]:
    """rows in manifest order -> rows in load order. Sources not in `order` are dropped when `order` is given."""
    pos = {id(r): i for i, r in enumerate(rows)}
    if order is not None:
        rows = [r for r in rows if r["source"] in order]
    src = (lambda r: order.index(r["source"])) if order is not None else (lambda r: 0)
    return sorted(rows, key=lambda r: (src(r), r.get("as_of") or "", pos[id(r)]))


def files_of(exports: Path, source: str, rows: list[dict] | None = None) -> list[Path]:
    """The loadable files of one source, oldest first, in the same order load_manifest.py loads them."""
    rows = read_manifest(exports) if rows is None else rows
    return [exports / r["file"] for r in load_order(loadable(rows)) if r["source"] == source]

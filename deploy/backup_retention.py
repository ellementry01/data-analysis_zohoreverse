"""
Backup retention (pre-cloud checklist Phase 6, 3 Dec 2026). Lists, and with --apply removes, old database dumps.

    python deploy/backup_retention.py <backups folder>                 # dry run: prints what it would keep and remove
    python deploy/backup_retention.py <backups folder> --apply         # removes them
    options: --keep 3 (newest dumps kept per family)  --months 12 (newest dump of each of the last N months also kept)

Rule (proposed in the checklist; the owner decides the numbers): per family, keep the newest --keep dumps plus the newest
dump of each calendar month for the last --months months. Families: ellementry_dw_* and ellementry_analytics_*.
- The daily job's own ellementry_dw_auto_* dumps are never touched here: sync/daily.py keeps the newest 5 and removes the
  rest once older than 14 days.
- An encrypted copy (<dump>.age) follows its dump: kept or removed together.
- The date comes from the file name (_YYYY-MM-DD); files without one are never removed.
- Nothing is removed from a family that has no dump from the last 3 days: if backups stopped, the old ones stay.
Only the standard library, so it runs on the laptop and the server alike.
"""
from __future__ import annotations

import argparse
import datetime as dt
import re
import sys
from dataclasses import dataclass
from pathlib import Path

FAMILIES = ("ellementry_dw_", "ellementry_analytics_")
AUTO_PREFIX = "ellementry_dw_auto_"
NAME = re.compile(r"^(?P<family>ellementry_(?:dw|analytics)_)(?P<date>\d{4}-\d{2}-\d{2})(?P<rest>[^/\\]*?)\.dump(?:\.age)?$")
FRESH_DAYS = 3


@dataclass(frozen=True)
class Dump:
    key: str          # the dump's file name without .age: a dump and its encrypted copy share it
    family: str
    day: dt.date
    files: tuple[Path, ...]


def find_dumps(folder: Path) -> tuple[list[Dump], list[Path]]:
    """Dumps that retention applies to, and files it leaves alone (auto dumps, undated names, anything else)."""
    groups: dict[str, list[Path]] = {}
    meta: dict[str, tuple[str, dt.date]] = {}
    ignored: list[Path] = []
    for f in sorted(folder.iterdir()):
        if not f.is_file():
            continue
        m = NAME.match(f.name)
        if f.name.startswith(AUTO_PREFIX) or not m:
            ignored.append(f)
            continue
        try:
            day = dt.date.fromisoformat(m["date"])
        except ValueError:
            ignored.append(f)
            continue
        key = f.name[:-4] if f.name.endswith(".age") else f.name
        groups.setdefault(key, []).append(f)
        meta[key] = (m["family"], day)
    dumps = [Dump(k, meta[k][0], meta[k][1], tuple(v)) for k, v in groups.items()]
    return dumps, ignored


def plan(dumps: list[Dump], today: dt.date, keep: int = 3, months: int = 12) -> tuple[list[Dump], list[Dump]]:
    """(kept, removed). Within a family, newest first by date then name (the _HHMM suffix sorts within a day)."""
    if keep < 1:
        raise ValueError("keep must be at least 1")
    kept: list[Dump] = []
    removed: list[Dump] = []
    first_month = (today.year * 12 + today.month - 1) - (months - 1)
    for family in FAMILIES:
        fam = sorted((d for d in dumps if d.family == family), key=lambda d: (d.day, d.key), reverse=True)
        if not fam:
            continue
        if (today - fam[0].day).days > FRESH_DAYS:      # backups stopped: keep everything until they run again
            kept.extend(fam)
            continue
        keep_keys = {d.key for d in fam[:keep]}
        seen_months: set[int] = set()
        for d in fam:                                   # newest of each month, within the last `months` months
            m = d.day.year * 12 + d.day.month - 1
            if m >= first_month and m not in seen_months:
                seen_months.add(m)
                keep_keys.add(d.key)
        for d in fam:
            (kept if d.key in keep_keys else removed).append(d)
    return kept, removed


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="List (or remove with --apply) old database dumps.")
    p.add_argument("folder", type=Path)
    p.add_argument("--keep", type=int, default=3)
    p.add_argument("--months", type=int, default=12)
    p.add_argument("--apply", action="store_true", help="remove the files (default: dry run)")
    p.add_argument("--today", type=dt.date.fromisoformat, default=None, help=argparse.SUPPRESS)
    a = p.parse_args(argv)
    if not a.folder.is_dir():
        print(f"not a folder: {a.folder}", file=sys.stderr)
        return 2
    dumps, ignored = find_dumps(a.folder)
    kept, removed = plan(dumps, a.today or dt.date.today(), a.keep, a.months)
    for d in sorted(kept, key=lambda d: d.key):
        print(f"keep    {d.key}" + (" (+ .age)" if len(d.files) > 1 else ""))
    size = sum(f.stat().st_size for d in removed for f in d.files)
    problems = 0
    for d in sorted(removed, key=lambda d: d.key):
        for f in d.files:
            if a.apply:
                try:
                    f.unlink()
                except OSError as e:
                    problems += 1
                    print(f"PROBLEM could not remove {f.name}: {e.strerror}", file=sys.stderr)
                    continue
            print(f"{'removed' if a.apply else 'remove '} {f.name}")
    print(f"{len(kept)} kept, {len(removed)} {'removed' if a.apply else 'to remove'} ({size / 1048576:,.0f} MB)"
          f", {len(ignored)} other file(s) left alone"
          + ("" if a.apply else "; dry run, nothing removed (add --apply)"))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

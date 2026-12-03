"""
Archive of every downloaded export file, sorted by where it came from, what it is, and the day it was downloaded
(owner, 3 Dec 2026: the laptop keeps every file; the server keeps 90 days). Standard library only.

    python deploy/export_archive.py archive <inbox> <archive> [--mode 640] [--dry-run]
        Sorts the download folders under <inbox> (exports/_inbox) into <archive>:
            <archive>/<source>/<type>/<YYYY>/<YYYY-MM>/<YYYY-MM-DD>__<file name>
        e.g. expand/retail_sales/2026/2026-12/2026-12-03__ERP_RETAIL_SALES__2026-04-01_2026-12-02__3b9e5740.xlsx
        Copies; never moves or changes the originals. --mode sets the copies' permissions (the server's outbox: 640,
        so the laptop's pull user can read them through the outbox folder's group).
        A file whose sha256 is already in the archive is not added again. ARCHIVE_INDEX.tsv lists every file.
    python deploy/export_archive.py prune <exports> <outbox> --days 90 [--apply]
        Server only. Removes the outbox copies the laptop has confirmed (outbox RECEIVED.tsv), the confirmed downloads
        older than --days from exports/_inbox, and the filed copies (exports/<folder>/... with their MANIFEST.tsv rows, moved
        to MANIFEST_PRUNED.tsv) filed before the oldest download the laptop has not confirmed. The newest file of each
        source in MANIFEST.tsv always stays. Dry run unless --apply.

Sources: expand (ERP_*), franchise (FRANCHISE_*), blinkit, instamart, amazon (raw downloads, not the converted files),
and manual (anything else, e.g. hand downloads in exports/_inbox/stock_month_end), typed by its inbox folder.
The download day comes from the file's .meta.json (downloaded_at, India time), else a YYYY-MM-DD folder name in its
path, else the file's modified time.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
INDEX = "ARCHIVE_INDEX.tsv"
RECEIVED = "RECEIVED.tsv"
INDEX_HEADER = "archived\tsha256\tbytes\tdownloaded\tsource\ttype\torigin\n"
# inbox folders that hold converted copies of raw downloads kept elsewhere: not archived (the raw file is)
DERIVED_TOP = {"portals", "amazon"}
DERIVED_PARTS = {"normalised"}
SKIP_NAMES = {"CONVERT_LOG.tsv", "MANIFEST.tsv"}
DATE_DIR = re.compile(r"^(?:\w+_)?(\d{4}-\d{2}-\d{2})$")
PREFIXES = (  # file-name prefix -> source; the type is the rest of the name before "__"
    ("ERP_", "expand"), ("FRANCHISE_", "franchise"), ("BLINKIT_PB_", "blinkit"), ("BLINKIT_", "blinkit"),
    ("INSTAMART_SP_", "instamart"), ("INSTAMART_BP_", "instamart"), ("INSTAMART_", "instamart"), ("AMAZON_", "amazon"),
)


@dataclass(frozen=True)
class Item:
    path: Path          # the file in the inbox
    origin: str         # its path relative to the inbox, with /
    source: str
    kind: str
    day: dt.date
    sidecar: Path | None


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def is_derived(rel: tuple[str, ...]) -> bool:
    top = rel[0]
    return (top in DERIVED_TOP or top.startswith("instamart_inbox_") or any(p in DERIVED_PARTS for p in rel[:-1])
            or any(p.startswith("test_") for p in rel[:-1]))


def classify(rel: tuple[str, ...]) -> tuple[str, str]:
    """(source, type) from the file name; anything unknown is manual/<inbox folder>."""
    name = rel[-1]
    stem = name.split("__", 1)[0] if "__" in name else ""
    for prefix, source in PREFIXES:
        if stem.startswith(prefix) and len(stem) > len(prefix):
            return source, stem[len(prefix):].lower()
    return "manual", re.sub(r"[^a-z0-9_.-]+", "_", rel[0].lower()) if len(rel) > 1 else "other"


def download_day(p: Path, rel: tuple[str, ...], sidecar: Path | None) -> dt.date:
    if sidecar:
        try:
            ts = json.loads(sidecar.read_text(encoding="utf-8")).get("downloaded_at")
            if ts:
                return dt.datetime.fromisoformat(ts).astimezone(IST).date()
        except (OSError, ValueError, AttributeError):
            pass
    for part in reversed(rel[:-1]):
        m = DATE_DIR.match(part)
        if m:
            try:
                return dt.date.fromisoformat(m[1])
            except ValueError:
                pass
    return dt.datetime.fromtimestamp(p.stat().st_mtime, IST).date()


def scan(inbox: Path) -> list[Item]:
    items = []
    for p in sorted(inbox.rglob("*")):
        if not p.is_file() or p.name.endswith((".meta.json", ".partial")) or p.name in SKIP_NAMES:
            continue
        rel = p.relative_to(inbox).parts
        if len(rel) < 2 or rel[0].startswith(".") or is_derived(rel):
            continue
        sidecar = p.with_name(p.name + ".meta.json")
        sidecar = sidecar if sidecar.is_file() else None
        source, kind = classify(rel)
        items.append(Item(p, "/".join(rel), source, kind, download_day(p, rel, sidecar), sidecar))
    return items


def read_index(archive: Path) -> list[dict]:
    f = archive / INDEX
    if not f.is_file():
        return []
    lines = f.read_text(encoding="utf-8").splitlines()
    keys = lines[0].split("\t") if lines else []
    return [dict(zip(keys, ln.split("\t"))) for ln in lines[1:] if ln.strip()]


def target_for(archive: Path, it: Item, digest: str) -> Path:
    d = it.day
    folder = archive / it.source / it.kind / f"{d:%Y}" / f"{d:%Y-%m}"
    t = folder / f"{d:%Y-%m-%d}__{it.path.name}"
    if t.exists():                                   # same name, other bytes: keep both
        t = folder / f"{d:%Y-%m-%d}__{it.path.stem}__{digest[:8]}{it.path.suffix}"
    return t


def place(src: Path, dst: Path, mode: int | None) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".partial")
    shutil.copy2(src, tmp)
    if mode is not None:
        os.chmod(tmp, mode)
    os.replace(tmp, dst)


def share(dest: Path, mode: int) -> None:
    """The server's outbox: folders 2750 (group inherited, readable by the pull user's group) and the index at `mode`.
    The daily job runs with umask 077, so new folders would otherwise be 0700."""
    dir_mode = 0o2700 | (0o050 if mode & 0o040 else 0)
    for d in [dest, *(x for x in dest.rglob("*") if x.is_dir())]:
        os.chmod(d, dir_mode)
    if (dest / INDEX).is_file():
        os.chmod(dest / INDEX, mode)


def archive(inbox: Path, dest: Path, mode: int | None = None, dry_run: bool = False, out=print) -> int:
    index = read_index(dest)
    known = {r["sha256"] for r in index}
    added = skipped = 0
    fh = None
    for it in scan(inbox):
        digest = sha256(it.path)
        if digest in known:
            skipped += 1
            continue
        t = target_for(dest, it, digest)
        rel = t.relative_to(dest).as_posix()
        if not dry_run:
            place(it.path, t, mode)
            if it.sidecar:
                place(it.sidecar, t.with_name(t.name + ".meta.json"), mode)
            if sha256(t) != digest:
                raise SystemExit(f"PROBLEM: {rel} differs from its original after copying")
            # 3 Dec 2026 review: the row is written right after its file, so a failure later in the run never leaves
            # placed copies without rows (the next run would copy them again under a __<sha8> name)
            if fh is None:
                dest.mkdir(parents=True, exist_ok=True)
                f = dest / INDEX
                fh = open(f, "a", encoding="utf-8", newline="\n")
                if not f.exists() or f.stat().st_size == 0:
                    fh.write(INDEX_HEADER)
            fh.write(f"{rel}\t{digest}\t{it.path.stat().st_size}\t{it.day.isoformat()}\t{it.source}\t{it.kind}\t{it.origin}\n")
            fh.flush()
        known.add(digest)
        added += 1
        out(f"{'would add' if dry_run else 'added'} {rel}")
    if fh is not None:
        fh.close()
    if mode is not None and not dry_run and dest.is_dir():
        share(dest, mode)
    out(f"{added} {'to add' if dry_run else 'added'}, {skipped} already in the archive")
    return 0


# ---------------------------------------------------------------- server: 90-day clean-up
def received(outbox: Path) -> set[str]:
    f = outbox / RECEIVED
    if not f.is_file():
        return set()
    return {ln.split("\t")[0] for ln in f.read_text(encoding="utf-8").splitlines() if re.match(r"^[0-9a-f]{64}\b", ln)}


def prune(exports: Path, outbox: Path, days: int, today: dt.date, apply: bool = False, out=print) -> int:
    if days < 1:
        raise ValueError("days must be at least 1")
    cutoff = today - dt.timedelta(days=days)
    got = received(outbox)
    index = read_index(outbox)
    # the oldest download the laptop has not confirmed: nothing filed from that day on is removed
    unconfirmed = [dt.date.fromisoformat(r["downloaded"]) for r in index if r["sha256"] not in got]
    safe_before = min([cutoff, *unconfirmed]) if unconfirmed else cutoff
    gone = 0
    inbox = exports / "_inbox"
    for r in index:
        if r["sha256"] not in got:
            continue
        paths = [outbox / r["archived"], outbox / (r["archived"] + ".meta.json")]     # the laptop has it: copy not needed
        if dt.date.fromisoformat(r["downloaded"]) < cutoff:
            paths += [inbox / r["origin"], inbox / (r["origin"] + ".meta.json")]
        for p in paths:
            if p.is_file():
                gone += 1
                out(f"{'removed' if apply else 'remove '} {p.relative_to(exports if p.is_relative_to(exports) else outbox).as_posix()}")
                if apply:
                    p.unlink()
    if apply:                                         # folders the removals left empty (the outbox root stays)
        for d in sorted((x for x in outbox.rglob("*") if x.is_dir()), key=lambda x: len(x.parts), reverse=True):
            try:
                d.rmdir()
            except OSError:
                pass                                  # not empty
    # Filed copies (MANIFEST.tsv rows) and their copy as received under _originals/ (3 Dec 2026 review):
    #  - a file whose sha256 is a download in the index: only once the laptop confirmed it, and older than the cutoff;
    #  - any other file (converted from a download, e.g. the portal reports): only if made after archiving began and
    #    before the oldest download the laptop has not confirmed (safe_before);
    #  - with no index at all, nothing filed is removed; the newest file per source always stays.
    man = exports / "MANIFEST.tsv"
    downloads = {r["sha256"] for r in index}
    first = min((dt.date.fromisoformat(r["downloaded"]) for r in index), default=None)
    if man.is_file() and first is None:
        out("no download index in the outbox yet: no filed file is removed")
    elif man.is_file():
        lines = man.read_text(encoding="utf-8").splitlines(keepends=True)
        head, body = lines[:1], lines[1:]
        cols = head[0].rstrip("\n").split("\t") if head else []
        si, fi, hi = cols.index("source"), cols.index("file"), cols.index("sha256")
        oi = cols.index("original") if "original" in cols else None
        newest: dict[str, tuple[float, int]] = {}
        stamp: dict[int, float | None] = {}
        for i, ln in enumerate(body):
            parts = ln.rstrip("\n").split("\t")
            p = exports / parts[fi]
            stamp[i] = p.stat().st_mtime if p.is_file() else None
            if stamp[i] is not None and (parts[si] not in newest or stamp[i] >= newest[parts[si]][0]):
                newest[parts[si]] = (stamp[i], i)
        keep_rows = {i for _, i in newest.values()}
        ts = lambda day: dt.datetime.combine(day, dt.time(), IST).timestamp()   # noqa: E731
        kept, pruned = [], []
        for i, ln in enumerate(body):
            parts = ln.rstrip("\n").split("\t")
            sha = parts[hi] if hi < len(parts) else ""
            if sha in downloads:
                ok = sha in got and stamp[i] is not None and stamp[i] < ts(cutoff)
            else:
                ok = stamp[i] is not None and ts(first) <= stamp[i] < ts(safe_before)
            if i not in keep_rows and ok:
                pruned.append(ln)
                orig = parts[oi] if oi is not None and oi < len(parts) else ""
                extra = [exports / orig] if orig.startswith("_originals/") and orig != parts[fi] else []
                for p in [exports / parts[fi], *extra]:
                    if p.is_file():
                        gone += 1
                        out(f"{'removed' if apply else 'remove '} {p.relative_to(exports).as_posix()}"
                            + (" (and its MANIFEST.tsv row)" if p == exports / parts[fi] else ""))
                        if apply:
                            p.unlink()
            else:
                kept.append(ln)
        if apply and (exports / "_originals").is_dir():   # day folders the removals left empty
            for d in (exports / "_originals").iterdir():
                if d.is_dir():
                    try:
                        d.rmdir()
                    except OSError:
                        pass
        if pruned and apply:
            pf = exports / "MANIFEST_PRUNED.tsv"
            with open(pf, "a", encoding="utf-8", newline="") as fh:
                if not pf.exists() or pf.stat().st_size == 0:
                    fh.writelines(head)
                fh.writelines(pruned)
            tmp = man.with_name("MANIFEST.tsv.partial")
            tmp.write_text("".join(head + kept), encoding="utf-8", newline="")
            os.replace(tmp, man)
    out(f"{gone} file(s) {'removed' if apply else 'to remove'} (outbox copies the laptop has; working files older than "
        f"{cutoff} the laptop has)"
        + ("" if apply else "; dry run, nothing removed (add --apply)"))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    a1 = sub.add_parser("archive")
    a1.add_argument("inbox", type=Path); a1.add_argument("archive", type=Path)
    a1.add_argument("--mode", type=lambda s: int(s, 8), default=None); a1.add_argument("--dry-run", action="store_true")
    a2 = sub.add_parser("prune")
    a2.add_argument("exports", type=Path); a2.add_argument("outbox", type=Path)
    a2.add_argument("--days", type=int, default=90); a2.add_argument("--apply", action="store_true")
    a2.add_argument("--today", type=dt.date.fromisoformat, default=None, help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    if a.cmd == "archive":
        if not a.inbox.is_dir():
            print(f"not a folder: {a.inbox}", file=sys.stderr); return 2
        return archive(a.inbox, a.archive, a.mode, a.dry_run)
    if not a.exports.is_dir() or not a.outbox.is_dir():
        print("exports and outbox must be folders", file=sys.stderr); return 2
    return prune(a.exports, a.outbox, a.days, a.today or dt.datetime.now(IST).date(), a.apply)


if __name__ == "__main__":
    sys.exit(main())

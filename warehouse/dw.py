"""
Runs warehouse commands with the admin login from .env (ADMIN_DATABASE_URL), without ever printing it.

    python dw.py loader load ERP_RETAIL_SALES <file>            # any `python -m loader ...` command
    python dw.py transform run [database]                       # defaults to the database in the URL
    python dw.py seeds [database]                               # load the reviewed seed CSVs
    python dw.py agents run [all|stock|operations]              # rule-based agents after a build (writes insight alerts)
    python dw.py build <new_database>                           # fresh schema build (build_db.sh)
    python dw.py psql [-c "SQL"] [-f file.sql]                  # psql on the warehouse
    python dw.py backup [file]                                  # pg_dump --format=custom, then verified
    DW_DATABASE=dw_test python dw.py pytest [-q ...]            # test suites, never against ellementry_dw

Set DW_DATABASE to point any command at another database (e.g. a trial copy).
"""
from __future__ import annotations

import datetime as dt
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

from dotenv import dotenv_values

HERE = Path(__file__).resolve().parent
WINDOWS_PG_BIN = Path(r"C:\Program Files\PostgreSQL\18\bin")


def find_pg_bin() -> Path:
    # 2 Dec 2026 review: PG_BIN if set, else the Windows install folder, else the folder holding psql on PATH (Ubuntu:
    # /usr/bin), so the Linux server needs no configuration. Windows behaviour is unchanged.
    if os.environ.get("PG_BIN"):
        return Path(os.environ["PG_BIN"])
    if WINDOWS_PG_BIN.is_dir():
        return WINDOWS_PG_BIN
    found = shutil.which("psql")
    return Path(found).parent if found else WINDOWS_PG_BIN


PG_BIN = find_pg_bin()


def pg_env() -> tuple[dict, str]:
    url = os.environ.get("ADMIN_DATABASE_URL") or dotenv_values(HERE / ".env").get("ADMIN_DATABASE_URL")
    if not url:
        sys.exit("ADMIN_DATABASE_URL is not set (warehouse/.env)")
    u = urlsplit(url)
    db = os.environ.get("DW_DATABASE") or u.path.lstrip("/")
    env = dict(os.environ, PGPORT=str(u.port or 5432), PGDATABASE=db)
    # A URL without a host (postgresql://dw_owner@/ellementry_dw) means the local Unix socket, so peer authentication
    # works on the Linux server (Phase 5, 3 Dec 2026). Only set what the URL gives; Windows URLs name localhost as before.
    for k in ("PGHOST", "PGUSER", "PGPASSWORD"):
        env.pop(k, None)
    if u.hostname:
        env["PGHOST"] = u.hostname
    elif os.name == "posix":
        # the libpq bundled in the psycopg wheel looks for the socket in /tmp; Debian/Ubuntu's server puts it here
        sock = next((d for d in ("/run/postgresql", "/var/run/postgresql") if os.path.isdir(d)), None)
        if sock:
            env["PGHOST"] = sock
    if u.username:
        env["PGUSER"] = unquote(u.username)
    if u.password:
        env["PGPASSWORD"] = unquote(u.password)
    env.pop("DATABASE_URL", None)            # the loader would prefer it over the PG* variables
    env["PATH"] = str(PG_BIN) + os.pathsep + env.get("PATH", "")
    return env, db


COMMANDS = ("loader", "transform", "agents", "seeds", "build", "pytest", "psql", "backup")
VALUE_FLAGS = {"--started-by"}               # the transform/agents options that take a value


class Usage(Exception):
    """A command line dw.py cannot run as given (printed, exit code 2)."""


def split_flags(rest: list[str]) -> tuple[list[str], list[str]]:
    """Positional words and flags, wherever the flags stand. A flag in VALUE_FLAGS keeps the word after it."""
    pos, flags, i = [], [], 0
    while i < len(rest):
        t = rest[i]
        if t.startswith("-") and t != "-":
            flags.append(t)
            if t in VALUE_FLAGS and i + 1 < len(rest):
                flags.append(rest[i + 1]); i += 1
        else:
            pos.append(t)
        i += 1
    return pos, flags


def command_args(cmd: str, rest: list[str], db: str) -> list[str]:
    """What dw.py runs for `cmd rest` (2 Dec 2026 review, Batch C). Before, a flag could land where a word was
    expected: `transform run --started-by X` lost the database, `agents run --started-by X` took the flag as the
    agent, `seeds --x` used "--x" as the database, and `backup --help` passed "--help" to pg_dump as the file and
    reported "backup OK". Flags now pass through to the command that owns them; commands with no flags refuse them.
    For build and backup the result is [database] / [file]; main runs those itself."""
    if cmd == "loader":                      # the loader, pytest and psql own all their flags
        return [sys.executable, "-m", "loader", *rest]
    if cmd == "pytest":
        return [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", *rest]
    if cmd == "psql":
        return [str(PG_BIN / "psql"), "-v", "ON_ERROR_STOP=1", *rest]
    pos, flags = split_flags(rest)
    if cmd == "transform":                   # python -m transform run <database> [--started-by NAME]
        return [sys.executable, "-m", "transform", pos[0] if pos else "run", pos[1] if len(pos) > 1 else db,
                *pos[2:], *flags]
    if cmd == "agents":                      # python -m agents run <which> <database> [--started-by NAME]
        if pos and pos[0] != "run":
            raise Usage(f"agents: unknown subcommand {pos[0]!r} (use: agents run [all|stock|operations])")
        return [sys.executable, "-m", "agents", "run", pos[1] if len(pos) > 1 else "all", db, *pos[2:], *flags]
    if flags:
        raise Usage(f"{cmd} takes no flags (got {' '.join(flags)}); DW_DATABASE picks the database")
    if cmd == "seeds":
        if len(pos) > 1:
            raise Usage("seeds takes at most one database name")
        return [sys.executable, "-m", "loader.seeds", pos[0] if pos else db]
    if cmd == "build":
        if len(pos) != 1:
            raise Usage("build takes exactly one new database name")
        return pos
    if cmd == "backup":
        if len(pos) > 1:
            raise Usage("backup takes at most one file name")
        return [pos[0] if pos else str(HERE.parent / "backups" / f"{db}_{dt.datetime.now():%Y-%m-%d_%H%M}.dump")]
    raise Usage(f"unknown command {cmd!r}")


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__); return 2
    cmd, rest = argv[0], argv[1:]
    if cmd in ("-h", "--help", "help"):
        print(__doc__); return 0
    if cmd not in COMMANDS:                  # checked before reading .env
        print(__doc__)
        print(f"dw.py: unknown command {cmd!r}" + (" (flags go after the command; DW_DATABASE picks the database)"
                                                   if cmd.startswith("-") else ""), file=sys.stderr)
        return 2
    env, db = pg_env()
    try:
        args = command_args(cmd, rest, db)
    except Usage as e:
        print(f"dw.py: {e}", file=sys.stderr); return 2
    if cmd == "build":                       # same files, same order as build_db.sh, without needing bash on Windows
        files = re.findall(r"\b\d{3}_\w+\.sql\b", (HERE / "build_db.sh").read_text(encoding="utf-8"))
        for f in files:
            print(f">> {f}", flush=True)
            r = subprocess.run([str(PG_BIN / "psql"), "-d", args[0], "-v", "ON_ERROR_STOP=1", "-q", "--single-transaction",
                                "-f", str(HERE / "sql" / f)], env=env)
            if r.returncode:
                return r.returncode
        print("Build complete.")
        return 0
    if cmd == "pytest":                      # tests against a DISPOSABLE database: set DW_DATABASE to it
        if db == "ellementry_dw":
            sys.exit("refusing to run tests against ellementry_dw: set DW_DATABASE to a disposable copy")
        env.update(DW_TEST_DATABASE=db, DW_TRANSFORM_DB=db)
    if cmd == "backup":
        out = args[0]
        # 3 Dec 2026 review: pg_dump writes <out>.partial; only a dump that pg_restore can list gets the real name, so a
        # failed or cut-off dump is never encrypted, sent off the server or counted by backup retention.
        part = out + ".partial"
        private = os.name == "posix"         # security review S5: a dump holds customer data; Windows is left as it is
        old_umask = os.umask(0o077) if private else None   # so a new backup folder is 0700 and pg_dump's file 0600
        try:
            Path(out).parent.mkdir(parents=True, exist_ok=True)
            r = subprocess.run([str(PG_BIN / "pg_dump"), "--format=custom", "--file", part, db], env=env)
        finally:
            if private:
                os.umask(old_umask)
        if private and Path(part).exists():
            os.chmod(part, 0o600)            # also when pg_dump overwrote an existing file, which keeps its old mode
        if r.returncode == 0:
            r = subprocess.run([str(PG_BIN / "pg_restore"), "--list", part], env=env, stdout=subprocess.DEVNULL)
        if r.returncode == 0:
            os.replace(part, out)
        else:
            Path(part).unlink(missing_ok=True)
        print(f"backup {'OK' if r.returncode == 0 else 'FAILED'}: {out}")
        return r.returncode
    return subprocess.run(args, cwd=HERE, env=env).returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

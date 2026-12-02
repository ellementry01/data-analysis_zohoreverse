"""2 Dec 2026 code review, Batch C (warehouse Python). Made-up rows only, no database, nothing loaded or built."""
import datetime as dt
import hashlib
import json
import sys
import types
from pathlib import Path

import pandas as pd
import psycopg
import pytest

import dw
import reconcile
from loader import __main__ as loader_cli
from loader import inbox_sync as ib
from loader import load as L
from loader import normalise_qc_portals as N
from loader.validate import ContractError

PY = sys.executable


# ---- 1. dw.py: flags never take the place of a word, and every existing command line still works

def test_existing_command_lines_are_unchanged():
    assert dw.command_args("transform", ["run"], "dbx") == [PY, "-m", "transform", "run", "dbx"]
    assert dw.command_args("transform", [], "dbx") == [PY, "-m", "transform", "run", "dbx"]
    assert dw.command_args("transform", ["run", "other"], "dbx") == [PY, "-m", "transform", "run", "other"]
    assert dw.command_args("agents", ["run", "all"], "dbx") == [PY, "-m", "agents", "run", "all", "dbx"]
    assert dw.command_args("agents", ["run", "stock"], "dbx") == [PY, "-m", "agents", "run", "stock", "dbx"]
    assert dw.command_args("agents", [], "dbx") == [PY, "-m", "agents", "run", "all", "dbx"]
    assert dw.command_args("seeds", [], "dbx") == [PY, "-m", "loader.seeds", "dbx"]
    assert dw.command_args("seeds", ["new_db"], "dbx") == [PY, "-m", "loader.seeds", "new_db"]
    assert dw.command_args("build", ["new_db"], "dbx") == ["new_db"]
    assert dw.command_args("backup", ["x.dump"], "dbx") == ["x.dump"]
    default, = dw.command_args("backup", [], "dbx")
    assert Path(default).name.startswith("dbx_") and Path(default).parent.name == "backups"
    # loader, psql and pytest own their flags: passed through untouched
    assert dw.command_args("loader", ["load", "S", "f.xlsx", "--as-of", "2026-11-30", "--dry-run"], "dbx")[3:] == \
        ["load", "S", "f.xlsx", "--as-of", "2026-11-30", "--dry-run"]
    assert dw.command_args("psql", ["-At", "-F", "\t", "-c", "select 1"], "dbx")[1:] == \
        ["-v", "ON_ERROR_STOP=1", "-At", "-F", "\t", "-c", "select 1"]
    assert dw.command_args("pytest", ["-q", "-k", "x"], "dbx")[-3:] == ["-q", "-k", "x"]


def test_started_by_goes_to_the_command_wherever_it_stands():
    # before: `transform run --started-by me` lost the database; `agents run --started-by me` took the flag as the agent
    assert dw.command_args("transform", ["run", "--started-by", "me"], "dbx") == \
        [PY, "-m", "transform", "run", "dbx", "--started-by", "me"]
    assert dw.command_args("transform", ["--started-by", "me"], "dbx") == \
        [PY, "-m", "transform", "run", "dbx", "--started-by", "me"]
    assert dw.command_args("agents", ["run", "--started-by", "me"], "dbx") == \
        [PY, "-m", "agents", "run", "all", "dbx", "--started-by", "me"]
    assert dw.command_args("agents", ["--started-by=me", "run", "stock"], "dbx") == \
        [PY, "-m", "agents", "run", "stock", "dbx", "--started-by=me"]


def test_unknown_flags_reach_the_command_and_are_not_swallowed():
    # transform's own argparse then refuses --dry-run, instead of it being read as the subcommand
    assert dw.command_args("transform", ["--dry-run"], "dbx")[-1] == "--dry-run"
    assert dw.command_args("transform", ["--dry-run"], "dbx")[3:5] == ["run", "dbx"]


@pytest.mark.parametrize("cmd,rest", [("seeds", ["--dry-run"]), ("backup", ["--help"]), ("build", ["-x", "db"]),
                                      ("build", []), ("seeds", ["a", "b"]), ("backup", ["a", "b"]), ("agents", ["go"])])
def test_commands_without_flags_refuse_them(cmd, rest):
    # before: `backup --help` passed "--help" to pg_dump as the file and printed "backup OK"; `seeds --x` used "--x" as the database
    with pytest.raises(dw.Usage):
        dw.command_args(cmd, rest, "dbx")


def test_usage_errors_exit_2_without_running_anything(monkeypatch, capsys):
    monkeypatch.setattr(dw, "pg_env", lambda: ({}, "dbx"))
    monkeypatch.setattr(dw.subprocess, "run", lambda *a, **k: pytest.fail("nothing may run"))
    assert dw.main(["backup", "--help"]) == 2
    assert "backup takes no flags" in capsys.readouterr().err


def test_a_flag_before_the_command_is_refused_before_reading_env(monkeypatch, capsys):
    monkeypatch.setattr(dw, "pg_env", lambda: pytest.fail(".env is not needed to refuse a command line"))
    assert dw.main(["--database", "x", "transform"]) == 2
    assert "flags go after the command" in capsys.readouterr().err
    assert dw.main(["--help"]) == 0


def test_dw_database_still_picks_the_database(monkeypatch):
    monkeypatch.setenv("ADMIN_DATABASE_URL", "postgresql://u:p@localhost:5432/ellementry_dw")
    monkeypatch.setenv("DW_DATABASE", "ellementry_dw_trial")
    env, db = dw.pg_env()
    assert db == "ellementry_dw_trial" and env["PGDATABASE"] == "ellementry_dw_trial"
    assert dw.command_args("transform", ["run"], db)[-1] == "ellementry_dw_trial"


# ---- 2. load.py: the real reason a file was rejected is kept

class FakeConn:
    def __init__(self, registered):
        self.registered, self.closed = registered, False

    def execute(self, *a):
        return types.SimpleNamespace(fetchone=lambda: (True,) if self.registered else None)

    def rollback(self):
        pass

    def commit(self):
        pass

    def close(self):
        self.closed = True


def _reject(monkeypatch, tmp_path):
    f = tmp_path / "f.xlsx"; f.write_bytes(b"x")
    monkeypatch.setattr(L, "load_contract", lambda s: {"status": "verified", "as_of_required": False})
    monkeypatch.setattr(L, "read_workbook", lambda p: (_ for _ in ()).throw(ContractError("column BILLNUM is missing")))
    return f


def test_an_unregistered_source_still_shows_why_the_file_was_rejected(monkeypatch, tmp_path):
    f = _reject(monkeypatch, tmp_path)
    conn = FakeConn(registered=False)
    monkeypatch.setattr(L, "connect", lambda: conn)
    with pytest.raises(L.LoadRefused) as e:
        L.load_file("NEW_SOURCE", f)
    assert "not registered" in str(e.value) and "column BILLNUM is missing" in str(e.value)
    assert isinstance(e.value.__cause__, ContractError) and conn.closed


def test_a_database_that_cannot_be_reached_does_not_hide_the_rejection(monkeypatch, tmp_path, capsys):
    f = _reject(monkeypatch, tmp_path)
    monkeypatch.setattr(L, "connect", lambda: (_ for _ in ()).throw(psycopg.OperationalError("connection refused")))
    with pytest.raises(ContractError) as e:
        L.load_file("ERP_RETAIL_SALES", f)
    assert "column BILLNUM is missing" in str(e.value) and "connection refused" in e.value.__notes__[0]
    # the CLI prints the note under the REJECTED line
    assert loader_cli.main(["load", "ERP_RETAIL_SALES", str(f)]) == 1
    err = capsys.readouterr().err
    assert "REJECTED" in err and "column BILLNUM is missing" in err and "could not be recorded" in err


def test_a_registered_source_records_the_failure_and_raises_the_real_error(monkeypatch, tmp_path):
    f = _reject(monkeypatch, tmp_path)
    seen = []
    monkeypatch.setattr(L, "connect", lambda: FakeConn(registered=True))
    monkeypatch.setattr(L, "_record_failure", lambda c, s, p, d, parsed, a, w, err: seen.append(err))
    with pytest.raises(ContractError):
        L.load_file("ERP_RETAIL_SALES", f)
    assert len(seen) == 1 and "BILLNUM" in str(seen[0])


# ---- 3. reconcile: blank keys are kept, as in staging

def test_blank_keys_are_kept_like_staging():
    d = pd.DataFrame({"k": ["A", None, " ", "A ", None, "  ", "B"], "_file": [0, 0, 0, 1, 1, 1, 0], "v": range(7)})
    kept = reconcile.latest_file_rows(d, [d["k"]])
    # 'A' (trimmed) and the empty cells and the whitespace-only keys: latest file wins per group; 'B' only in file 0
    assert sorted(kept["v"]) == [3, 4, 5, 6]


def test_dispatch_rows_with_no_delivery_number_are_not_collapsed():
    d = pd.DataFrame({"k": [None, None, "D1", "D1 "], "_file": [0, 0, 0, 1]})
    assert len(reconcile.latest_file_rows(d, [d["k"]])) == 3


def test_numeric_keys_are_not_stripped():
    d = pd.DataFrame({"k": ["1", "1"], "fy": [2025.0, 2026.0], "_file": [0, 1]})
    assert len(reconcile.latest_file_rows(d, [d["k"], d["fy"]])) == 2


# ---- 5. reconcile: a source with no files prints DIFF lines, never crashes

def test_sources_without_files_are_diff_lines(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(reconcile, "sql", lambda q: [["2026-04-01", "2026-11-30"]] if "transform_run" in q else [])
    monkeypatch.setattr(reconcile, "files", lambda exports, source: [])
    assert reconcile.main(tmp_path) == 1
    out = capsys.readouterr().out
    assert "DIFF retail invoice lines in period" in out and "no ERP_RETAIL_SALES files" in out
    assert "no WMS_DISPATCH files" in out and "no BLINKIT_SALES files" in out and "no INSTAMART_SALES files" in out
    assert "0 of 10 checks agree" in out


def test_stack_of_nothing_is_none():
    assert reconcile.stack([], lambda f: pd.DataFrame()) is None


# ---- 4. portal files: the default date is India's, whatever the computer's timezone

class _UtcEvening(dt.datetime):
    @classmethod
    def now(cls, tz=None):
        t = dt.datetime(2026, 12, 1, 20, 0, tzinfo=dt.timezone.utc)      # 01:30 on 2 Dec in India
        return t.astimezone(tz) if tz else t.replace(tzinfo=None)


def test_india_today_after_midnight_ist_on_a_utc_server(monkeypatch):
    monkeypatch.setattr(N, "dt", types.SimpleNamespace(datetime=_UtcEvening, timezone=dt.timezone, timedelta=dt.timedelta,
                                                       date=dt.date))
    assert N.india_today() == dt.date(2026, 12, 2)


def test_an_instamart_stock_file_without_a_date_gets_india_today(monkeypatch, tmp_path):
    monkeypatch.setattr(N, "read_lookup", lambda: {("INSTAMART", "222"): {"sku_code": "WDTEA0968"}})
    monkeypatch.setattr(N, "india_today", lambda: dt.date(2026, 12, 2))
    import csv
    f = tmp_path / "INSTAMART_SP_SOH__x.csv"
    with open(f, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh); w.writerow(N.EXPECTED["instamart-soh"])
        w.writerow(["Ambient", "BLR IM1", "BANGALORE", "222", "Spoon", "K", "S", "1095", "Home", "365", "0", "[]", "0", "22"])
    line = N.convert_file("instamart-soh", f, tmp_path / "out", None, True)
    assert "INSTAMART_INVENTORY__2026-12-02.xlsx" in line
    meta = json.loads((tmp_path / "out" / "INSTAMART_INVENTORY__2026-12-02.xlsx.meta.json").read_text(encoding="utf-8"))
    assert meta["as_of"] == "2026-12-02"


def test_no_local_date_is_left_in_the_converters():
    for p in Path(N.__file__).parent.glob("*.py"):
        text = p.read_text(encoding="utf-8")
        assert "date.today()" not in text and "datetime.now()" not in text, p.name


# ---- 6. inbox_sync: a different file with an already-collected name is kept, not skipped

def _make(folder, name, content):
    (folder / name).write_bytes(content)
    meta = {"source": "ERP_PURCHASE_ORDER", "kind": "state", "original_name": "PO.xlsx", "downloaded_at": "2026-12-02T01:40:00+00:00",
            "period_from": None, "period_to": None, "as_of": "2026-12-02", "report": "po", "load": False,
            "sha256": hashlib.sha256(content).hexdigest()}
    (folder / (name + ".meta.json")).write_text(json.dumps(meta), encoding="utf-8")


def test_a_different_file_with_a_collected_name_is_kept_beside_it(tmp_path):
    ex, inbox = tmp_path / "exports", tmp_path / "inbox"; ex.mkdir(); inbox.mkdir()
    name = "ERP_PURCHASE_ORDER__2026-12-02.xlsx"
    _make(inbox, name, b"first")
    ib.process_folder(ex, inbox)
    _make(inbox, name, b"second, different")
    done, problems = ib.process_folder(ex, inbox)
    sha8 = hashlib.sha256(b"second, different").hexdigest()[:8]
    kept = ex / "_collected/ERP_PURCHASE_ORDER" / f"ERP_PURCHASE_ORDER__2026-12-02__{sha8}.xlsx"
    assert not problems and f"collected as _collected/ERP_PURCHASE_ORDER/{kept.name}" in done[0]
    assert kept.read_bytes() == b"second, different" and kept.with_name(kept.name + ".meta.json").exists()
    assert (ex / "_collected/ERP_PURCHASE_ORDER" / name).read_bytes() == b"first"
    done, _ = ib.process_folder(ex, inbox)                       # the same second file again: skipped
    assert "already collected" in done[0]
    assert len(list((ex / "_collected/ERP_PURCHASE_ORDER").glob("*.xlsx"))) == 2


def test_the_same_file_again_is_still_skipped(tmp_path):
    ex, inbox = tmp_path / "exports", tmp_path / "inbox"; ex.mkdir(); inbox.mkdir()
    _make(inbox, "ERP_PURCHASE_ORDER__2026-12-02.xlsx", b"same")
    ib.process_folder(ex, inbox)
    done, _ = ib.process_folder(ex, inbox)
    assert "already collected" in done[0]
    assert len(list((ex / "_collected/ERP_PURCHASE_ORDER").glob("*.xlsx"))) == 1

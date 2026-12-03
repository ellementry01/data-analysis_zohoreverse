"""Tests for deploy/backup_retention.py (stdlib only; run: python -m pytest deploy/tests -q)."""
from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import backup_retention as br  # noqa: E402

TODAY = dt.date(2026, 12, 3)


def make(folder: Path, *names: str) -> None:
    for n in names:
        (folder / n).write_bytes(b"x")


def run(folder: Path, *extra: str) -> int:
    return br.main([str(folder), "--today", TODAY.isoformat(), *extra])


def test_keeps_newest_three_and_one_per_month(tmp_path):
    make(tmp_path,
         "ellementry_dw_2026-12-03_0003_pre995.dump", "ellementry_dw_2026-12-02_1607_prebatch.dump",
         "ellementry_dw_2026-12-02_1434.dump", "ellementry_dw_2026-12-02_1345.dump",
         "ellementry_dw_2026-11-30_1953.dump", "ellementry_dw_2026-11-17_1133.dump",
         "ellementry_dw_2026-10-30_1226.dump", "ellementry_dw_2026-10-21_before_110.dump")
    assert run(tmp_path, "--apply") == 0
    left = sorted(p.name for p in tmp_path.iterdir())
    assert left == ["ellementry_dw_2026-10-30_1226.dump", "ellementry_dw_2026-11-30_1953.dump",
                    "ellementry_dw_2026-12-02_1434.dump", "ellementry_dw_2026-12-02_1607_prebatch.dump",
                    "ellementry_dw_2026-12-03_0003_pre995.dump"]


def test_dry_run_removes_nothing(tmp_path, capsys):
    make(tmp_path, *(f"ellementry_dw_2026-12-0{d}_1000.dump" for d in range(1, 4)), "ellementry_dw_2026-11-02_1000.dump",
         "ellementry_dw_2026-11-01_1000.dump")
    assert run(tmp_path) == 0
    assert len(list(tmp_path.iterdir())) == 5
    out = capsys.readouterr().out
    assert "remove  ellementry_dw_2026-11-01_1000.dump" in out and "dry run" in out


def test_auto_dumps_and_other_files_left_alone(tmp_path):
    make(tmp_path, *(f"ellementry_dw_auto_2026-11-{d:02d}_1030.dump" for d in range(1, 20)),
         "before_trial.json", "analytics.env_2026-11-10_pre-eval", "ellementry_dw_2026-11-02_1731.dump.partial",
         "ellementry_dw_2026-12-03_1000.dump")
    assert run(tmp_path, "--apply") == 0
    assert len(list(tmp_path.iterdir())) == 23


def test_age_copy_follows_its_dump(tmp_path):
    make(tmp_path, *(f"ellementry_analytics_2026-12-0{d}_0130.dump" for d in range(1, 4)),
         "ellementry_analytics_2026-11-20_0130.dump", "ellementry_analytics_2026-11-20_0130.dump.age",
         "ellementry_analytics_2026-11-21_0130.dump", "ellementry_analytics_2026-11-21_0130.dump.age")
    assert run(tmp_path, "--apply") == 0
    left = {p.name for p in tmp_path.iterdir()}
    assert "ellementry_analytics_2026-11-20_0130.dump" not in left
    assert "ellementry_analytics_2026-11-20_0130.dump.age" not in left
    assert {"ellementry_analytics_2026-11-21_0130.dump", "ellementry_analytics_2026-11-21_0130.dump.age"} <= left


def test_families_are_separate(tmp_path):
    make(tmp_path, *(f"ellementry_dw_2026-12-0{d}_1000.dump" for d in range(1, 4)),
         "ellementry_analytics_2026-11-26_pre-merge.dump", "ellementry_analytics_2026-11-26_pre-dashboards.dump",
         "ellementry_analytics_2026-12-02_0130.dump")
    assert run(tmp_path, "--apply") == 0
    assert len(list(tmp_path.iterdir())) == 6


def test_nothing_removed_when_backups_stopped(tmp_path):
    make(tmp_path, *(f"ellementry_dw_2026-11-{d:02d}_1000.dump" for d in range(1, 20)))
    assert run(tmp_path, "--apply") == 0
    assert len(list(tmp_path.iterdir())) == 19


def test_old_months_beyond_window_go(tmp_path):
    make(tmp_path, "ellementry_dw_2026-12-03_1000.dump", "ellementry_dw_2026-12-02_1000.dump",
         "ellementry_dw_2026-12-01_1000.dump", "ellementry_dw_2025-12-31_1000.dump", "ellementry_dw_2026-01-31_1000.dump")
    assert run(tmp_path, "--apply", "--months", "12") == 0
    left = {p.name for p in tmp_path.iterdir()}
    assert "ellementry_dw_2025-12-31_1000.dump" not in left       # 12 months = Jan..Dec 2026: Dec 2025 is outside
    assert "ellementry_dw_2026-01-31_1000.dump" in left           # the oldest month inside the window


def test_keep_must_be_positive():
    import pytest
    with pytest.raises(ValueError):
        br.plan([], TODAY, keep=0)

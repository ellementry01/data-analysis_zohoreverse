import datetime as dt

import pytest

from transform.__main__ import resolve_period_end


def test_yesterday_is_the_day_before_the_run():
    assert resolve_period_end("yesterday", today=dt.date(2026, 11, 25)) == "2026-11-24"
    assert resolve_period_end(" Yesterday ", today=dt.date(2026, 4, 1)) == "2026-03-31"


def test_a_fixed_date_is_kept():
    assert resolve_period_end("2026-09-15") == "2026-09-15"


def test_anything_else_is_refused():
    with pytest.raises(ValueError):
        resolve_period_end("last month")

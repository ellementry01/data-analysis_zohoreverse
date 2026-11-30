"""Reorder rules (docs/AVAILABILITY_PLAN_V2.md): the owner's worked example and the edge cases. Pure maths, no database."""
from datetime import date

import pytest

from app.services import reorder_calc as rc

S = rc.Settings()
EXAMPLE = [300, 240, 210, 210, 240, 270]          # six months of forecast, each month 30 days (the owner's example)


def sku(**kw):
    base = dict(sku_code="X", grade="A", moq=200, mlt_days=60, warehouse_qty=780)
    base.update(kw)
    return rc.SkuInput(**base)


def test_the_owners_worked_example():
    fc = rc.MonthListForecast(EXAMPLE)
    r = rc.evaluate(sku(), fc, S)
    assert r.calc_status == "OK"
    assert r.ideal_stock == pytest.approx(850)            # (300 + 240 + 210) + 50% of 200
    assert r.reorder_point == pytest.approx(790)          # 850 - 0.3 x 200
    assert r.stock_position == 780 and r.order_now is True and r.watch_list is False
    assert r.stock_at_arrival == pytest.approx(240)       # 780 - (300 + 240)
    assert r.needed == pytest.approx(690)                 # (210 + 210 + 240 + 270) - 240
    assert r.order_qty == 690                             # above the MOQ of 200
    assert r.cover_months_at_arrival == pytest.approx(240 / 210)
    assert r.below_one_month_at_arrival is False and r.stockout_before_arrival is False and r.never_triggers is False


def test_stock_above_the_reorder_point_is_watch_list_then_ok():
    fc = rc.MonthListForecast(EXAMPLE)
    r = rc.evaluate(sku(warehouse_qty=800), fc, S)          # 790 < 800 < 850
    assert r.order_now is False and r.watch_list is True and r.order_qty == 0 and r.suggested_qty is not None
    r = rc.evaluate(sku(warehouse_qty=900), fc, S)
    assert r.order_now is False and r.watch_list is False


def test_order_trigger_is_inclusive_and_uses_the_grade():
    fc = rc.MonthListForecast(EXAMPLE)
    assert rc.evaluate(sku(warehouse_qty=790), fc, S).order_now is True                      # position <= reorder point
    assert rc.evaluate(sku(warehouse_qty=791), fc, S).order_now is False
    b = rc.evaluate(sku(grade="B", warehouse_qty=760), fc, S)                                # 850 - 0.5 x 200 = 750
    assert b.reorder_point == pytest.approx(750) and b.order_now is False
    c = rc.evaluate(sku(grade="C", warehouse_qty=710), fc, S)                                # 850 - 0.7 x 200 = 710
    assert c.reorder_point == pytest.approx(710) and c.order_now is True


def test_stock_position_adds_every_component_and_never_goes_negative():
    i = sku(warehouse_qty=100, store_qty=20, stock_under_grn_qty=30, blocked_qty=10, open_po_qty=40)
    assert rc.stock_position(i) == 180
    assert rc.stock_position(sku(warehouse_qty=5, blocked_qty=50, open_po_qty=0)) == 0


def test_order_quantity_is_the_moq_when_needed_is_smaller_and_never_negative():
    fc = rc.MonthListForecast([10, 10, 10, 10, 10, 10])
    r = rc.evaluate(sku(moq=200, warehouse_qty=0), fc, S)
    assert r.order_now is True and r.needed > 0 and r.order_qty == 200                       # needs 40, MOQ is 200
    r = rc.evaluate(sku(moq=200, warehouse_qty=1000), fc, S)
    assert r.needed < 0 and r.suggested_qty == 200 and r.order_qty == 0                       # cover is plentiful


def test_stockout_before_arrival_and_below_one_month():
    fc = rc.MonthListForecast(EXAMPLE)
    r = rc.evaluate(sku(warehouse_qty=500), fc, S)           # MLT sales are 540 > 500
    assert r.stockout_before_arrival is True and r.stock_at_arrival == 0 and r.cover_months_at_arrival == 0
    assert r.below_one_month_at_arrival is True


def test_never_triggers_when_the_reorder_point_is_not_positive():
    fc = rc.MonthListForecast([0, 0, 0, 0, 0, 0])
    r = rc.evaluate(sku(moq=100, grade="C", warehouse_qty=0), fc, S)    # ideal 50, reorder point 50 - 70 = -20
    assert r.never_triggers is True and r.order_now is False
    assert r.cover_months_at_arrival is None


@pytest.mark.parametrize("kw,why", [(dict(grade=None), "No grade"), (dict(grade="D"), "No grade"), (dict(moq=None), "No MOQ"),
                                    (dict(moq=0), "No MOQ"), (dict(mlt_days=None), "No MLT")])
def test_nothing_is_invented_when_a_planning_field_is_missing(kw, why):
    r = rc.evaluate(sku(**kw), rc.MonthListForecast(EXAMPLE), S)
    assert r.calc_status.startswith(why) and r.order_now is None and r.order_qty == 0 and r.ideal_stock is None


def test_order_value_is_units_times_cost_and_blank_when_cost_is_missing():
    fc = rc.MonthListForecast(EXAMPLE)
    assert rc.evaluate(sku(unit_cost=50.0), fc, S).order_value == 690 * 50
    assert rc.evaluate(sku(unit_cost=None), fc, S).order_value is None
    assert rc.evaluate(sku(unit_cost=50.0, warehouse_qty=2000), fc, S).order_value == 0


# ---------------------------------------------------------------------------------------------- the forecast

def months(first: date, values):
    return {rc.add_months(first, i): v for i, v in enumerate(values)}


def test_growth_factor_is_clamped_and_falls_back_to_one():
    as_of = date(2026, 9, 15)                                       # last complete months: Jun, Jul, Aug 2026
    sales = {**months(date(2025, 6, 1), [100, 100, 100]), **months(date(2026, 6, 1), [150, 150, 150])}
    assert rc.growth_factor(sales, as_of, S)[0] == pytest.approx(1.5)
    sales.update(months(date(2026, 6, 1), [900, 900, 900]))
    assert rc.growth_factor(sales, as_of, S)[0] == 2.0               # held at the maximum
    sales.update(months(date(2026, 6, 1), [1, 1, 1]))
    assert rc.growth_factor(sales, as_of, S)[0] == 0.5               # held at the minimum
    assert rc.growth_factor(months(date(2026, 6, 1), [50, 50, 50]), as_of, S)[0] == 1.0     # last year missing
    assert rc.growth_factor({**months(date(2025, 6, 1), [0, 0, 0]), **months(date(2026, 6, 1), [9, 9, 9])}, as_of, S)[0] == 1.0


def test_last_complete_months_depend_on_the_as_of_day():
    assert rc.last_complete_months(date(2026, 9, 15), 3) == [date(2026, 6, 1), date(2026, 7, 1), date(2026, 8, 1)]
    assert rc.last_complete_months(date(2026, 9, 30), 3) == [date(2026, 7, 1), date(2026, 8, 1), date(2026, 9, 1)]


def test_forecast_is_same_month_last_year_times_growth():
    as_of = date(2026, 9, 15)
    sales = {**months(date(2025, 4, 1), [10] * 17), rc.add_months(date(2025, 10, 1), 0): 40}   # Oct 2025 = 40, the rest 10
    f, why = rc.monthly_forecast(sales, as_of, 6, S, launch=date(2024, 1, 1), data_start=date(2025, 4, 1))
    assert why["method"].startswith("same month last year") and why["growth"] == pytest.approx(1.0)
    assert f[date(2026, 10, 1)] == 40 and f[date(2026, 11, 1)] == 10 and f[date(2026, 9, 1)] == 10


def test_a_month_12_or_more_ahead_uses_the_last_complete_same_month_not_the_part_month():
    # as of 15 Sep 2026, Sep 2026 is not complete: Sep 2027 must use Sep 2025, not count as 0
    as_of = date(2026, 9, 15)
    sales = {**months(date(2025, 4, 1), [10] * 17), date(2025, 9, 1): 30, date(2026, 9, 1): 4}
    f, _ = rc.monthly_forecast(sales, as_of, 13, S, launch=date(2024, 1, 1), data_start=date(2025, 4, 1))
    assert f[date(2026, 9, 1)] == 30 and f[date(2027, 9, 1)] == 30
    fc = rc.Forecast(f, as_of)
    year = fc.between(0, fc.offset_after_months(0, 12))      # 16 Sep 2026 - 15 Sep 2027: a full 12 months of sales
    assert year == pytest.approx(30 * 15 / 30 + 10 * 11 + 30 * 15 / 30)


def test_a_month_with_more_returns_than_sales_forecasts_zero_not_a_negative_number():
    as_of = date(2026, 9, 15)
    sales = {**months(date(2025, 4, 1), [10] * 17), date(2025, 10, 1): -23.0}
    f, _ = rc.monthly_forecast(sales, as_of, 6, S, launch=date(2024, 1, 1), data_start=date(2025, 4, 1))
    assert f[date(2026, 10, 1)] == 0 and min(f.values()) >= 0


def test_new_sku_uses_the_average_monthly_sales_since_launch():
    as_of = date(2026, 9, 15)
    sales = months(date(2026, 3, 1), [60, 80, 100, 120, 140, 160])                     # Mar to Aug 2026
    f, why = rc.monthly_forecast(sales, as_of, 3, S, launch=date(2026, 3, 10), data_start=date(2025, 4, 1))
    assert why["method"].startswith("new SKU") and why["history_months"] == 6
    assert all(v == pytest.approx(110) for v in f.values())
    f, why = rc.monthly_forecast({}, as_of, 3, S, launch=None, first_sale=None)
    assert why["method"] == "no history" and all(v == 0 for v in f.values())


def test_part_months_are_spread_evenly_over_their_days():
    as_of = date(2026, 9, 15)
    fc = rc.Forecast({date(2026, 9, 1): 300.0, date(2026, 10, 1): 310.0}, as_of)
    assert fc.between(0, 15) == pytest.approx(150)                  # Sep 16-30: 15 days of 10 a day
    assert fc.between(0, 46) == pytest.approx(150 + 310)            # to the end of October: 31 days of 10 a day
    assert fc.between(10, 10) == 0
    assert fc.offset_after_months(0, 1) == 30                       # 15 Sep to 15 Oct


def test_projection_marks_order_and_arrival_and_never_goes_negative():
    fc = rc.MonthListForecast(EXAMPLE, as_of=date(2026, 9, 15))
    i = sku()
    r = rc.evaluate(i, fc, S)
    p = rc.projection(i, fc, S, r)
    assert p["order_date"] == "2026-09-15" and p["arrival_date"] == "2026-11-14"
    assert p["points"][0]["without_order"] == 780 and all(x["without_order"] >= 0 and x["with_order"] >= 0 for x in p["points"])
    after = [x for x in p["points"] if x["day"] >= 60]
    assert all(x["with_order"] > x["without_order"] for x in after[:3])
    assert p["ideal_stock"] == r.ideal_stock and p["reorder_point"] == r.reorder_point


def test_order_quantity_rounds_up_like_excel_ignoring_float_noise():
    # needed = 4 months after arrival (5 x 30 = 150 units, plus float noise) - 0 at arrival: Excel's ROUNDUP orders 150, not 151
    fc = rc.MonthListForecast([0.1, 0.1] + [150.00000000001 / 4] * 6)
    r = rc.evaluate(sku(moq=10, mlt_days=60, warehouse_qty=0), fc, S)
    assert r.needed == pytest.approx(150) and r.needed > 150
    assert r.suggested_qty == 150
    fc = rc.MonthListForecast([0.1, 0.1] + [150.4 / 4] * 6)
    assert rc.evaluate(sku(moq=10, mlt_days=60, warehouse_qty=0), fc, S).suggested_qty == 151

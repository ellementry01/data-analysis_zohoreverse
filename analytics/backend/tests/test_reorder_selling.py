"""'Currently selling' rule of the reorder list: net sales above 0 in the last 3 complete months."""
from datetime import date

from app.services import reorder as svc

AS_OF = date(2026, 9, 15)                    # last 3 complete months: Jun, Jul, Aug 2026


def test_a_product_is_selling_when_the_last_three_complete_months_net_above_zero():
    assert svc.is_selling({date(2026, 8, 1): 5.0}, AS_OF)
    assert svc.is_selling({date(2026, 6, 1): 10.0, date(2026, 8, 1): -3.0}, AS_OF)


def test_older_sales_the_current_part_month_and_net_returns_do_not_count():
    assert not svc.is_selling({date(2026, 5, 1): 500.0}, AS_OF)                 # May is before the window
    assert not svc.is_selling({date(2026, 9, 1): 50.0}, AS_OF)                  # September has not ended
    assert not svc.is_selling({date(2026, 7, 1): 4.0, date(2026, 8, 1): -4.0}, AS_OF)
    assert not svc.is_selling({}, AS_OF)

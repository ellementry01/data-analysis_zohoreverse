"""Reorder check for the Bagru warehouse: the owner's rules (docs/AVAILABILITY_PLAN_V2.md), as pure functions.

No database in here. The warehouse supplies plain facts (mart.v_reorder_*), `reorder.py` loads them and calls this module,
and every figure the dashboard shows is one of the results below, so each number can be traced to a step:

  1 forecast        per SKU and month: last year's same month x growth factor (new SKUs: average monthly sales since launch)
  2 stock position  warehouse + store + stock under GRN - blocked + open PO quantity (never negative)
  3 ideal stock     forecast for the next (MLT + buffer) days + extra stock (a share of MOQ)
  4 order trigger   reorder point = ideal stock - k x MOQ (k by grade); order now when stock position <= reorder point
  5 order quantity  larger of MOQ or the 4 months after arrival less the stock still there on arrival
  6 checks          months of cover at arrival, below 1 month, stockout before arrival, never triggers
"""
from __future__ import annotations

import calendar
import math
from dataclasses import dataclass, field, asdict
from datetime import date, timedelta

GRADES = ("A", "B", "C")


@dataclass
class Settings:
    buffer_days: int = 30                      # safety stock, added to MLT
    extra_moq_share: float = 0.5               # extra stock = this share of MOQ (all SKUs)
    k_a: float = 0.3                           # order trigger below ideal stock, as a share of MOQ, by grade
    k_b: float = 0.5
    k_c: float = 0.7
    cover_months: int = 4                      # target cover after arrival, in months of forecast sales
    growth_min: float = 0.5
    growth_max: float = 2.0
    review_cycle: str = "weekly"               # shown on the page; not used in the maths

    def k(self, grade: str | None) -> float | None:
        return {"A": self.k_a, "B": self.k_b, "C": self.k_c}.get(grade or "")

    def as_dict(self) -> dict:
        return asdict(self)

    def validate(self) -> list[str]:
        bad = []
        if not 0 <= self.buffer_days <= 365:
            bad.append("buffer_days must be between 0 and 365")
        if not 0 <= self.extra_moq_share <= 5:
            bad.append("extra_moq_share must be between 0 and 5")
        for n in ("k_a", "k_b", "k_c"):
            if not 0 <= getattr(self, n) <= 5:
                bad.append(f"{n} must be between 0 and 5")
        if not 1 <= self.cover_months <= 12:
            bad.append("cover_months must be between 1 and 12")
        if not 0 < self.growth_min <= 1 <= self.growth_max <= 10:
            bad.append("growth limits need 0 < minimum <= 1 <= maximum <= 10")
        return bad


# ----------------------------------------------------------------------------------------------- calendar helpers

def month_start(d: date) -> date:
    return d.replace(day=1)


def add_months(d: date, n: int) -> date:
    i = d.year * 12 + d.month - 1 + n
    y, mo = divmod(i, 12)
    return date(y, mo + 1, min(d.day, calendar.monthrange(y, mo + 1)[1]))


def days_in_month(d: date) -> int:
    return calendar.monthrange(d.year, d.month)[1]


def month_end(d: date) -> date:
    return d.replace(day=days_in_month(d))


def last_complete_months(as_of: date, n: int) -> list[date]:
    """The n most recent months that had ended on or before as_of, oldest first (month start dates)."""
    last = month_start(as_of) if month_end(as_of) <= as_of else add_months(month_start(as_of), -1)
    return [add_months(last, -i) for i in range(n - 1, -1, -1)]


# ----------------------------------------------------------------------------------------------- step 1: the forecast

def growth_factor(sales: dict[date, float], as_of: date, s: Settings) -> tuple[float, str]:
    """Units of the last 3 complete months / the same 3 months a year earlier, held between the limits.
    1 when last year's 3 months are 0 or missing."""
    recent = last_complete_months(as_of, 3)
    now = sum(sales.get(m, 0) for m in recent)
    before_months = [add_months(m, -12) for m in recent]
    before = sum(sales.get(m, 0) for m in before_months)
    if before <= 0:
        return 1.0, "last year's 3 months are 0 or missing: factor 1"
    raw = now / before
    g = min(max(raw, s.growth_min), s.growth_max)
    note = f"{now:g} / {before:g} = {raw:.2f}" + (f", held at {g:g}" if g != raw else "")
    return g, note


def monthly_forecast(sales: dict[date, float], as_of: date, months_ahead: int, s: Settings, launch: date | None = None,
                     first_sale: date | None = None, data_start: date | None = None) -> tuple[dict[date, float], dict]:
    """Forecast for every month from the month of as_of to months_ahead months later (whole-month units).
    Returns the forecast and a small explanation (method, growth factor) for the dashboard."""
    first_month = month_start(as_of)
    months = [add_months(first_month, i) for i in range(months_ahead + 1)]
    complete = last_complete_months(as_of, 1)[0]
    start = launch or first_sale
    if start is not None:
        start = month_start(start)
        if data_start is not None and start < month_start(data_start):
            start = month_start(data_start)
    n_hist = 0
    if start is not None and start <= complete:
        n_hist = (complete.year - start.year) * 12 + complete.month - start.month + 1
    if start is None or n_hist == 0:
        return {m: 0.0 for m in months}, {"method": "no history", "growth": None, "growth_note": "no sales history", "history_months": 0}
    if n_hist < 12:
        avg = max(0.0, sum(sales.get(add_months(start, i), 0) for i in range(n_hist)) / n_hist)
        return {m: avg for m in months}, {"method": "new SKU: average monthly sales since launch", "growth": None,
                                         "growth_note": f"{n_hist} months of history", "history_months": n_hist}
    g, note = growth_factor(sales, as_of, s)

    def base(m: date) -> float:
        # same month last year; when that month is not complete yet (a forecast 12+ months ahead), the same month a year
        # earlier still, so e.g. Sep 2027 uses Sep 2025 instead of the half-loaded Sep 2026 (19 Nov 2026 fix)
        src = add_months(m, -12)
        while src > complete:
            src = add_months(src, -12)
        return sales.get(src, 0)

    # a month whose returns exceeded its sales (net below 0) forecasts 0, never a negative number
    return ({m: max(0.0, base(m) * g) for m in months},
            {"method": "same month last year x growth factor", "growth": g, "growth_note": note, "history_months": n_hist})


class Forecast:
    """Forecast units between day offsets after `as_of`. Each month's forecast is spread evenly over its days."""

    def __init__(self, monthly: dict[date, float], as_of: date):
        self.monthly, self.as_of = monthly, as_of

    def between(self, a: int, b: int) -> float:
        """Units forecast in the days a+1 .. b after as_of (a < b)."""
        if b <= a:
            return 0.0
        total, d, end = 0.0, self.as_of + timedelta(days=a + 1), self.as_of + timedelta(days=b)
        while d <= end:
            ms, me = month_start(d), month_end(d)
            upto = min(me, end)
            total += self.monthly.get(ms, 0.0) / days_in_month(d) * ((upto - d).days + 1)
            d = upto + timedelta(days=1)
        return total

    def offset_after_months(self, offset: int, n: int) -> int:
        """Day offset that lies n calendar months after the day at `offset`."""
        return (add_months(self.as_of + timedelta(days=offset), n) - self.as_of).days

    def day(self, offset: int) -> date:
        return self.as_of + timedelta(days=offset)


class MonthListForecast:
    """A forecast given as a plain list of 30-day months starting at as_of (used by the worked example and tests)."""

    def __init__(self, values: list[float], as_of: date | None = None):
        self.values, self.as_of = values, as_of or date(2026, 1, 1)

    def between(self, a: int, b: int) -> float:
        total = 0.0
        for day in range(a, b):
            i = day // 30
            total += (self.values[i] if i < len(self.values) else 0.0) / 30
        return total

    def offset_after_months(self, offset: int, n: int) -> int:
        return offset + 30 * n

    def day(self, offset: int) -> date:
        return self.as_of + timedelta(days=offset)


# ----------------------------------------------------------------------------------------------- steps 2 to 6

@dataclass
class SkuInput:
    sku_code: str
    grade: str | None
    moq: float | None
    mlt_days: int | None
    warehouse_qty: float = 0.0
    store_qty: float = 0.0
    stock_under_grn_qty: float = 0.0
    blocked_qty: float = 0.0
    open_po_qty: float = 0.0
    unit_cost: float | None = None


@dataclass
class SkuResult:
    sku_code: str
    calc_status: str                           # "OK" or why nothing could be worked out
    stock_position: float | None = None
    ideal_stock: float | None = None
    reorder_point: float | None = None
    order_now: bool | None = None
    watch_list: bool | None = None
    stock_at_arrival: float | None = None
    needed: float | None = None
    order_qty: int = 0                         # what to order now (0 when not ordering)
    suggested_qty: int | None = None           # what the rule would order if an order were placed
    order_value: float | None = None
    cover_months_at_arrival: float | None = None
    below_one_month_at_arrival: bool | None = None
    stockout_before_arrival: bool | None = None
    never_triggers: bool | None = None
    forecast_mlt: float | None = None          # forecast sales during MLT
    forecast_ideal_window: float | None = None
    forecast_after_arrival: float | None = None
    next_3_months: list[float] = field(default_factory=list)
    extra_stock: float | None = None
    k: float | None = None
    one_month_level: float | None = None


def stock_position(i: SkuInput) -> float:
    return max(0.0, i.warehouse_qty + i.store_qty + i.stock_under_grn_qty - i.blocked_qty + i.open_po_qty)


def evaluate(i: SkuInput, fc, s: Settings) -> SkuResult:
    r = SkuResult(sku_code=i.sku_code, calc_status="OK")
    k = s.k(i.grade)
    if k is None:
        r.calc_status = "No grade (A, B or C)"
        return r
    if i.moq is None or i.moq <= 0:
        r.calc_status = "No MOQ"
        return r
    if i.mlt_days is None or i.mlt_days <= 0:
        r.calc_status = "No MLT"
        return r
    mlt, moq = int(i.mlt_days), float(i.moq)
    pos = stock_position(i)
    window = fc.between(0, mlt + s.buffer_days)
    during_mlt = fc.between(0, mlt)
    extra = s.extra_moq_share * moq
    ideal = window + extra
    rop = ideal - k * moq
    order_now = pos <= rop
    after_end = fc.offset_after_months(mlt, s.cover_months)
    after = fc.between(mlt, after_end)
    at_arrival = max(0.0, pos - during_mlt)
    needed = after - at_arrival
    # Excel ROUNDUP to a whole unit, ignoring float noise: 146.0000000001 orders 146, not 147 (27 Nov 2026)
    qty = max(moq, math.ceil(max(needed, 0.0) - 1e-9))
    next_month = fc.between(mlt, fc.offset_after_months(mlt, 1))
    cover = at_arrival / next_month if next_month > 0 else None
    r.stock_position, r.ideal_stock, r.reorder_point = pos, ideal, rop
    r.order_now = order_now
    r.watch_list = (not order_now) and pos < ideal
    r.stock_at_arrival, r.needed = at_arrival, needed
    r.suggested_qty = int(qty)
    r.order_qty = int(qty) if order_now else 0
    r.order_value = r.order_qty * i.unit_cost if (order_now and i.unit_cost is not None and i.unit_cost > 0) else (0.0 if not order_now else None)
    r.cover_months_at_arrival = cover
    r.below_one_month_at_arrival = (cover < 1) if cover is not None else None
    r.stockout_before_arrival = during_mlt > pos
    r.never_triggers = rop <= 0
    r.forecast_mlt, r.forecast_ideal_window, r.forecast_after_arrival = during_mlt, window, after
    r.next_3_months = [fc.between(fc.offset_after_months(0, n) if n else 0, fc.offset_after_months(0, n + 1)) for n in range(3)]
    r.extra_stock, r.k, r.one_month_level = extra, k, next_month
    return r


def projection(i: SkuInput, fc, s: Settings, r: SkuResult, horizon_months: int = 6, step_days: int = 7) -> dict:
    """Projected stock for the next months, and the lines the chart draws. Stock never goes below 0. The order (if the rule
    says order now) is placed on the as-of date and arrives after the MLT."""
    pos = stock_position(i)
    end = fc.offset_after_months(0, horizon_months)
    arrival = int(i.mlt_days) if i.mlt_days else None
    points = []
    for d in list(range(0, end + 1, step_days)) + ([end] if end % step_days else []):
        base = max(0.0, pos - fc.between(0, d))
        with_order = base
        if r.order_now and arrival is not None and d >= arrival:
            with_order = max(0.0, pos + r.order_qty - fc.between(0, d))
        points.append({"date": fc.day(d).isoformat(), "day": d, "without_order": round(base, 1), "with_order": round(with_order, 1)})
    return {"points": points, "ideal_stock": r.ideal_stock, "reorder_point": r.reorder_point, "one_month_level": r.one_month_level,
            "order_date": fc.day(0).isoformat() if r.order_now else None,
            "arrival_date": fc.day(arrival).isoformat() if (r.order_now and arrival is not None) else None}

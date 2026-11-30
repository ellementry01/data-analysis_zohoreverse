"""Single-SKU availability dashboard: the reorder rule of the Stock availability page with every setting adjustable, plus a
day-by-day stock projection that applies the rule every day and the survival check.

A line-by-line port of the prototype `reports/reorder_model_scripts/engine.js` (evaluate + project), which matches the Excel
model reorder_model_formulas_2026-11-26_v2.xlsx on every SKU. At the default settings every figure equals reorder_calc.py
(tests/test_reorder_engine.py checks this SKU by SKU; scripts/check_reorder_engine.py checks it on the live data).

Units throughout. "Forecast for days a..b" = the sum of the daily forecast of days a..b after the as-of date (day 1 = the
day after as-of); each month's forecast is spread evenly over its days. No database in here: reorder.py loads the facts.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, fields, replace
from datetime import date, timedelta
from itertools import accumulate

from . import reorder_calc as rc

DAYS_PER_MONTH = 30.44          # survival check: days in an average month (365.25 / 12)
IDEAL_MONTHS = 5.0              # survival verdict: highest stock at or under this many months of own sales = Ideal
MAX_MONTHS = 12.0               # ... at or under this = Above ideal (keep); over it = Remove


@dataclass
class EngineSettings:
    as_of: date | None = None
    horizon_months: int = 24            # projection length
    open_po_days: int = 0               # today's open PO arrives after this many days (0 = after the MLT)
    buffer_days: int = 30
    extra_moq: float = 0.5
    k_a: float = 0.3
    k_b: float = 0.5
    k_c: float = 0.7
    cover_months: int = 4
    growth_min: float = 0.5
    growth_max: float = 2.0
    growth_lookback: int = 3
    hist_months: int = 12
    selling_lookback: int = 3
    moq_months: int = 8

    def k(self, grade: str | None) -> float | None:
        return {"A": self.k_a, "B": self.k_b, "C": self.k_c}.get(grade or "")

    def as_dict(self) -> dict:
        d = asdict(self)
        d["as_of"] = self.as_of.isoformat() if self.as_of else None
        return d

    @classmethod
    def from_saved(cls, s: rc.Settings, as_of: date | None) -> "EngineSettings":
        """The defaults: the workspace's saved reorder settings (what the Stock availability page uses) plus the fixed rules."""
        return cls(as_of=as_of, buffer_days=int(s.buffer_days), extra_moq=float(s.extra_moq_share), k_a=float(s.k_a),
                   k_b=float(s.k_b), k_c=float(s.k_c), cover_months=int(s.cover_months), growth_min=float(s.growth_min),
                   growth_max=float(s.growth_max))

    def updated(self, values: dict) -> "EngineSettings":
        names = {f.name: f.type for f in fields(self)}
        out = {}
        for k, v in values.items():
            if k not in names or v is None:
                continue
            if k == "as_of":
                out[k] = v if isinstance(v, date) else date.fromisoformat(str(v)[:10])
            elif k in ("extra_moq", "k_a", "k_b", "k_c", "growth_min", "growth_max"):
                out[k] = float(v)
            else:
                out[k] = int(round(float(v)))
        return replace(self, **out)


# Allowed ranges (the sliders' ranges); anything outside is refused by the endpoint.
RANGES = {"horizon_months": (6, 36), "open_po_days": (0, 365), "buffer_days": (0, 365), "extra_moq": (0, 5), "k_a": (0, 5),
          "k_b": (0, 5), "k_c": (0, 5), "cover_months": (1, 12), "growth_min": (0, 1), "growth_max": (1, 10),
          "growth_lookback": (1, 12), "hist_months": (1, 36), "selling_lookback": (1, 12), "moq_months": (1, 36)}


def validate(c: EngineSettings) -> list[str]:
    bad = [f"{k} must be between {lo} and {hi}" for k, (lo, hi) in RANGES.items() if not lo <= getattr(c, k) <= hi]
    if c.growth_min > c.growth_max:
        bad.append("growth_min must not be above growth_max")
    return bad


@dataclass
class Sku:
    sku: str
    grade: str | None = None
    moq: float | None = None
    mlt: int | None = None
    launch: date | None = None
    first: date | None = None
    cost: float | None = None
    wh: float | None = None
    store: float | None = None
    grn: float | None = None
    blocked: float | None = None
    po: float | None = None
    can: bool = False
    sales: dict[int, float] | None = None       # complete months only: month index -> net units


# ----------------------------------------------------------------------------------------------- calendar (month index)

def mi(d: date) -> int:
    return d.year * 12 + d.month - 1


def from_mi(i: int) -> date:
    return date(i // 12, i % 12 + 1, 1)


def dim(i: int) -> int:
    return rc.days_in_month(from_mi(i))


edate = rc.add_months          # Excel EDATE


class Data:
    """All SKUs' complete-month sales: `first`/`last` are the first and last complete months loaded (month indexes)."""

    def __init__(self, first: int, last: int):
        self.first, self.last = first, last

    @classmethod
    def from_sales(cls, sales: dict[str, dict[date, float]]) -> "Data":
        months = {mi(d) for per in sales.values() for d in per}
        return cls(min(months), max(months)) if months else cls(0, -1)

    def sv(self, s: Sku, i: int) -> float:
        return (s.sales or {}).get(i, 0.0) if self.first <= i <= self.last else 0.0

    def sum_range(self, s: Sku, a: int, b: int) -> float:
        return sum((s.sales or {}).get(i, 0.0) for i in range(max(a, self.first), min(b, self.last) + 1))


# ----------------------------------------------------------------------------------------------- the forecast

def last_complete(as_of: date) -> int:
    return mi(as_of) if rc.month_end(as_of) <= as_of else mi(as_of) - 1


class ForecastModel:
    def __init__(self, P: Data, s: Sku, c: EngineSettings, lc: int):
        self.P, self.s, self.c, self.lc = P, s, c, lc
        src = s.launch or s.first
        self.start = max(P.first, mi(src)) if src else None
        self.hist = 0 if self.start is None else (lc - self.start + 1 if self.start <= lc else 0)
        self.recent = P.sum_range(s, lc - c.growth_lookback + 1, lc)
        self.year_ago = P.sum_range(s, lc - c.growth_lookback - 11, lc - 12)
        self.growth = 1.0 if self.year_ago <= 0 else min(max(self.recent / self.year_ago, c.growth_min), c.growth_max)
        self.avg = 0.0 if self.hist == 0 else max(0.0, P.sum_range(s, self.start, lc) / self.hist)
        self.method = ("No history" if self.hist == 0 else "New SKU: average since launch" if self.hist < c.hist_months
                       else "Same month last year x growth")
        self._cache: dict[int, float] = {}

    def src_month(self, i: int) -> int:
        """The past month forecast month i copies: same month last year, or a year earlier still while that is not complete."""
        return i - 12 * max(1, -(-(i - self.lc) // 12))

    def fc(self, i: int) -> float:
        if i in self._cache:
            return self._cache[i]
        if self.hist == 0:
            v = 0.0
        elif self.hist < self.c.hist_months:
            v = self.avg
        else:
            v = max(0.0, self.growth * self.P.sv(self.s, self.src_month(i)))
        self._cache[i] = v
        return v


def daily_prefix(F: ForecastModel, as_of: date, n: int) -> list[float]:
    """pre[d] = forecast of days 1..d after as_of, so any window is one subtraction."""
    incs: list[float] = []
    t = as_of + timedelta(days=1)
    while len(incs) < n:                       # one run of equal daily values per month (same sums, in the same order)
        i, nd = mi(t), dim(mi(t))
        run = min(nd - t.day + 1, n - len(incs))
        incs.extend([F.fc(i) / nd] * run)
        t = t + timedelta(days=run)
    return list(accumulate(incs, initial=0.0))


def win(pre: list[float], a: int, b: int) -> float:
    a, b = max(a, 1), min(b, len(pre) - 1)
    return 0.0 if b < a else pre[b] - pre[a - 1]


def roundup(x: float) -> int:
    """Excel ROUNDUP to a whole unit, ignoring float noise (110.0000000001 -> 110, as the Excel model)."""
    return math.ceil(x - 1e-9)


# ----------------------------------------------------------------------------------------------- today's decision

def _n0(v) -> float:
    return 0.0 if v is None else float(v)


def evaluate(P: Data, s: Sku, c: EngineSettings, days: int | None = None) -> dict:
    """The Reorder Calc sheet, columns C-AN, for one SKU. `days` = length of the daily forecast (default: as the prototype)."""
    as_of = c.as_of
    lc = last_complete(as_of)
    F = ForecastModel(P, s, c, lc)
    k = c.k(s.grade)
    status = ("No grade (A, B or C)" if k is None else "No MOQ" if not (s.moq and s.moq > 0)
              else "No MLT" if not (s.mlt and s.mlt > 0) else "OK")
    on_hand = max(0.0, _n0(s.wh) + _n0(s.store) + _n0(s.grn) - _n0(s.blocked))
    position = max(0.0, _n0(s.wh) + _n0(s.store) + _n0(s.grn) - _n0(s.blocked) + _n0(s.po))
    selling = P.sum_range(s, lc - c.selling_lookback + 1, lc)
    r = {"sku": s.sku, "status": status, "k": k, "on_hand": on_hand, "position": position, "selling": selling,
         "on_list": bool(s.can) and selling > 0, "F": F, "lc": lc}
    if days is None:
        days = c.horizon_months * 31 + 800
        if s.mlt and s.mlt > 0:
            days = max(days, int(s.mlt) + 31 * max(12, c.cover_months, c.moq_months) + c.buffer_days + 40)
    pre = daily_prefix(F, as_of, days)
    r["pre"] = pre

    def dd(t: date) -> int:
        return (t - as_of).days

    r["next3"] = [win(pre, dd(edate(as_of, m - 1)) + 1, dd(edate(as_of, m))) for m in (1, 2, 3)]
    if status != "OK":
        return r
    moq, mlt = float(s.moq), int(s.mlt)
    arr = as_of + timedelta(days=mlt)
    r["arrival"] = arr
    r["f_mlt"] = win(pre, 1, mlt)
    r["f_mlt_buf"] = win(pre, 1, mlt + c.buffer_days)
    r["extra"] = c.extra_moq * moq
    r["ideal"] = r["f_mlt_buf"] + r["extra"]
    r["rop"] = r["ideal"] - k * moq
    r["order_now"] = position <= r["rop"]
    r["watch"] = (not r["order_now"]) and position < r["ideal"]
    r["at_arrival"] = max(0.0, position - r["f_mlt"])
    r["f_cover"] = win(pre, mlt + 1, dd(edate(arr, c.cover_months)))
    r["needed"] = r["f_cover"] - r["at_arrival"]
    r["suggested"] = max(moq, roundup(max(r["needed"], 0.0)))
    r["order_qty"] = r["suggested"] if r["order_now"] else 0
    r["order_value"] = r["order_qty"] * s.cost if (r["order_now"] and s.cost and s.cost > 0) else 0.0
    r["f1_after"] = win(pre, mlt + 1, dd(edate(arr, 1)))
    r["cover_at_arrival"] = r["at_arrival"] / r["f1_after"] if r["f1_after"] > 0 else None
    r["runs_out"] = r["f_mlt"] > position
    r["never_triggers"] = r["rop"] <= 0
    r["f_moq_months"] = win(pre, mlt + 1, dd(edate(arr, c.moq_months)))
    f12 = win(pre, mlt + 1, dd(edate(arr, 12)))
    r["moq_lasts"] = moq / (f12 / 12) if f12 > 0 else None
    r["moq_flag"] = r["f_moq_months"] < moq
    r["moq_cost"] = moq * s.cost if s.cost and s.cost > 0 else 0.0
    return r


# ----------------------------------------------------------------------------------------------- the projection

def project(P: Data, s: Sku, c: EngineSettings, r: dict) -> dict:
    """Apply the rule every day for horizon_months: stock falls by the daily forecast (never below 0: the rest is lost sales),
    orders arrive after the MLT; today's open PO arrives after open_po_days (0 = after the MLT)."""
    as_of = c.as_of
    n = (edate(as_of, c.horizon_months) - as_of).days
    out = {"day": [], "short": [], "on_hand": [], "position": [], "rop": [], "ideal": [], "orders": [], "lost": 0.0,
           "stockout_days": 0, "first_stockout": None}
    if r["status"] != "OK":
        return out
    pre, moq, mlt, k = r["pre"], float(s.moq), int(s.mlt), r["k"]
    on_hand = r["on_hand"]
    pipe: list[dict] = []
    po = max(0.0, r["position"] - r["on_hand"])
    if po > 0:
        pipe.append({"at": c.open_po_days if c.open_po_days > 0 else mlt, "qty": po, "existing": True})

    def decide(d: int) -> tuple[float, float, float]:
        position = on_hand + sum(o["qty"] for o in pipe)
        f_m, f_n = win(pre, d + 1, d + mlt), win(pre, d + 1, d + mlt + c.buffer_days)
        ideal = f_n + c.extra_moq * moq
        rop = ideal - k * moq
        if position <= rop:
            arr_t = as_of + timedelta(days=d + mlt)
            cover = win(pre, d + mlt + 1, (edate(arr_t, c.cover_months) - as_of).days)
            qty = max(moq, roundup(max(0.0, cover - max(0.0, position - f_m))))
            pipe.append({"at": d + mlt, "qty": qty})
            out["orders"].append({"placed": d, "arrives": d + mlt, "qty": qty, "value": qty * s.cost if s.cost and s.cost > 0 else 0.0,
                                  "position": position, "rop": rop})
        return on_hand + sum(o["qty"] for o in pipe), rop, ideal

    def push(d, short, st):
        out["day"].append(d); out["short"].append(short); out["on_hand"].append(on_hand)
        out["position"].append(st[0]); out["rop"].append(st[1]); out["ideal"].append(st[2])

    push(0, False, decide(0))
    for d in range(1, n + 1):
        for i in range(len(pipe) - 1, -1, -1):
            if pipe[i]["at"] <= d:
                on_hand += pipe[i]["qty"]
                pipe.pop(i)
        dem = pre[d] - pre[d - 1]
        sold = min(on_hand, dem)
        short = dem > 0 and on_hand < dem - 1e-9
        if short:
            out["lost"] += dem - sold
            out["stockout_days"] += 1
            if out["first_stockout"] is None:
                out["first_stockout"] = d
        on_hand -= sold
        push(d, short, decide(d))
    return out


# ----------------------------------------------------------------------------------------------- the survival check

def own_average(P: Data, s: Sku, lc: int) -> tuple[float, int]:
    """Average monthly net sales over the last 12 complete months, counting only the months since launch / first sale."""
    w0, w1 = lc - 11, lc
    m12 = [(s.sales or {}).get(i, 0.0) for i in range(w0, w1 + 1)]
    starts = [x for x in (s.launch, s.first) if x]
    has = any(v != 0 for v in m12)
    if not starts:
        active = 12 if has else 0
    else:
        active = max(0, w1 - max(w0, mi(min(starts))) + 1)
        if has and active == 0:
            active = 1
    return (max(0.0, sum(m12)) / active if active else 0.0), active


def _moq_months_max(k: float, ml: float, bufm: float, ext: float, cov: float, lim: float) -> float:
    """Largest MOQ-months that keeps the highest stock within `lim` months (<= 0: not possible), as the master workbook."""
    if cov > lim:
        return 0.0
    den = 1 + ext - k
    if den <= 0:
        peak = lim
    elif k > ext:
        peak = lim if (lim - bufm) / den > bufm / (k - ext) else (lim - bufm) / den
    else:
        peak = (lim - bufm) / den
    ideal = (lim - ml - bufm) / ext if ext > 0 else 1e9
    return min(peak, ideal)


def survival(P: Data, s: Sku, c: EngineSettings, lc: int) -> dict:
    avg, active = own_average(P, s, lc)
    k = c.k(s.grade)
    out = {"avg_sales": avg, "active_months": active, "ideal_limit": IDEAL_MONTHS, "max_limit": MAX_MONTHS,
           "days_per_month": DAYS_PER_MONTH}
    if not avg > 0:
        return {**out, "verdict": "No sales"}
    if k is None or not (s.moq and s.moq > 0) or not (s.mlt and s.mlt > 0):
        return {**out, "verdict": "Fix data"}
    moq = float(s.moq)
    mm, ml, bufm, ext, cov = moq / avg, s.mlt / DAYS_PER_MONTH, c.buffer_days / DAYS_PER_MONTH, c.extra_moq, float(c.cover_months)
    ideal = ml + bufm + ext * mm
    land = max(0.0, bufm + (ext - k) * mm)
    peak = max(land + mm, cov)
    hi = max(ideal, peak)
    verdict = "Ideal" if hi <= IDEAL_MONTHS else "Above ideal" if hi <= MAX_MONTHS else "Remove"
    why = None
    if verdict == "Remove":
        why = ("Lead time too long" if ml + bufm >= MAX_MONTHS else "One MOQ lasts more than the max" if mm > MAX_MONTHS
               else "MOQ + safety stock over the max")
    mx_ideal, mx_keep = (_moq_months_max(k, ml, bufm, ext, cov, lim) for lim in (IDEAL_MONTHS, MAX_MONTHS))
    return {**out, "verdict": verdict, "why": why, "moq_months": mm, "mlt_months": ml, "buffer_months": bufm, "k": k,
            "ideal_months": ideal, "land_months": land, "peak_months": peak, "highest_months": hi,
            "never_reorders": ideal - k * mm <= 0,
            "min_sales_ideal": moq / mx_ideal if mx_ideal > 0 else None,
            "min_sales_keep": moq / mx_keep if mx_keep > 0 else None,
            "max_moq_ideal": max(0, math.floor(avg * mx_ideal)), "max_moq_keep": max(0, math.floor(avg * mx_keep))}


# ----------------------------------------------------------------------------------------------- what-if

def with_overrides(s: Sku, ov: dict | None) -> Sku:
    """The what-if values of the view (never saved): grade, MOQ, MLT, stock on hand (replaces warehouse + store + GRN -
    blocked), open PO."""
    if not ov:
        return s
    e = replace(s)
    if "grade" in ov:
        e.grade = ov["grade"] or None
    if "moq" in ov:
        e.moq = ov["moq"]
    if "mlt" in ov:
        e.mlt = None if ov["mlt"] is None else int(ov["mlt"])
    if "po" in ov:
        e.po = ov["po"]
    if "stock" in ov:
        e.wh, e.store, e.grn, e.blocked = ov["stock"], 0.0, 0.0, 0.0
    return e

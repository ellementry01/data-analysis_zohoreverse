"""Single-SKU availability dashboard (/reorder/sku/<code>): the Stock availability page's rule with every setting adjustable
(reorder_engine.py), a day-by-day stock projection and the survival check, for one SKU at a time.

Reads the same workspace datasets as the Stock availability page (reorder.load). Nothing is saved: changed settings and
what-if values only change the view; the defaults are the workspace's saved reorder settings.
"""
from __future__ import annotations

import time
from dataclasses import replace
from datetime import date, timedelta

from sqlalchemy.orm import Session

from . import reorder as svc
from . import reorder_calc as rc
from . import reorder_engine as en
from .reorder import ReorderInputError, _d, _f, _iso

_CACHE: dict = {}
CACHE_SECONDS = 60           # the sliders call the endpoint many times a minute; the warehouse data changes once a day


def clear_cache() -> None:
    _CACHE.clear()


def engine_data(cat, ws_id: int) -> dict:
    """The reorder facts as engine inputs (cached for a minute per workspace)."""
    key = (ws_id, cat.schema)
    hit = _CACHE.get(key)
    if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
        return hit[1]
    inputs, sales, as_of, _ = svc.load(cat)
    skus = {}
    for row in inputs:
        code = row["sku_code"]
        skus[code] = en.Sku(
            sku=code, grade=row.get("grade"), moq=_f(row.get("moq")),
            mlt=int(row["mlt_days"]) if row.get("mlt_days") else None,
            launch=_d(row.get("launch_date")), first=_d(row.get("first_sale_month")), cost=_f(row.get("unit_cost")),
            wh=_f(row.get("warehouse_qty")), store=_f(row.get("store_qty")), grn=_f(row.get("stock_under_grn_qty")),
            blocked=_f(row.get("blocked_qty")), po=_f(row.get("open_po_qty")), can=bool(row.get("can_be_ordered")),
            sales={en.mi(d): v for d, v in sales.get(code, {}).items()})
    data = {"inputs": {r["sku_code"]: r for r in inputs}, "order": [r["sku_code"] for r in inputs], "as_of": as_of,
            "P": en.Data.from_sales(sales), "skus": skus}
    _CACHE[key] = (time.monotonic(), data)
    return data


def defaults(db: Session, ws_id: int, as_of: date | None) -> en.EngineSettings:
    return en.EngineSettings.from_saved(svc.get_settings(db, ws_id), as_of)


def settings_for(db: Session, ws_id: int, as_of: date, values: dict | None) -> tuple[en.EngineSettings, en.EngineSettings]:
    """(defaults, the settings asked for). Unknown names are refused, out-of-range values too."""
    default = defaults(db, ws_id, as_of)
    unknown = set(values or {}) - set(default.as_dict())
    if unknown:
        raise ReorderInputError(f"unknown setting(s): {', '.join(sorted(unknown))}")
    try:
        cur = default.updated(values or {})
    except (TypeError, ValueError) as e:
        raise ReorderInputError(f"a setting is not a number or date: {e}") from e
    bad = en.validate(cur)
    if not date(2020, 1, 1) <= cur.as_of <= as_of + timedelta(days=366):
        bad.append(f"as_of must be between 1 Jan 2020 and a year after {as_of.isoformat()}")
    if bad:
        raise ReorderInputError("; ".join(bad))
    return default, cur


def _flags(r: dict) -> dict:
    ok = r["status"] == "OK"
    return {"on_list": r["on_list"], "ok": ok, "order_now": ok and r["order_now"], "watch": ok and r["watch"],
            "moq_flag": ok and r["moq_flag"], "never": ok and r["never_triggers"]}


def index(cat, db: Session, ws_id: int, values: dict | None = None) -> dict:
    """Every SKU with the flags of the step-through filter, worked out with the given settings."""
    data = engine_data(cat, ws_id)
    if data["as_of"] is None:
        return {"as_of": None, "defaults": None, "settings": None, "skus": []}
    default, c = settings_for(db, ws_id, data["as_of"], values)
    out = []
    for code in data["order"]:
        s = data["skus"][code]
        # only the windows of today's decision are needed here, not the projection's
        n = (int(s.mlt) + 31 * max(12, c.cover_months, c.moq_months) + c.buffer_days + 40) if s.mlt and s.mlt > 0 else 100
        r = en.evaluate(data["P"], s, c, days=n)
        out.append({"sku": code, "name": data["inputs"][code].get("product_name"), "grade": s.grade, **_flags(r)})
    out.sort(key=lambda x: x["sku"])
    return {"as_of": data["as_of"].isoformat(), "defaults": default.as_dict(), "settings": c.as_dict(), "skus": out}


def _num(v, n=2):
    return None if v is None else round(float(v), n)


def run(P: en.Data, s: en.Sku, c: en.EngineSettings) -> dict:
    """Today's decision + the projection + the survival check for one SKU, as plain JSON."""
    r = en.evaluate(P, s, c)
    pr = en.project(P, s, c, r)
    F, as_of = r["F"], c.as_of
    ok = r["status"] == "OK"
    out = {k: (_num(v, 4) if isinstance(v, float) else v) for k, v in r.items() if k not in ("F", "pre", "arrival", "lc")}
    out["next3"] = [_num(x, 2) for x in r["next3"]]
    out["last_complete_month"] = en.from_mi(r["lc"]).isoformat()
    if ok:
        arr = r["arrival"]
        out["dates"] = {"arrival": arr.isoformat(), "ideal_window_end": (arr + timedelta(days=c.buffer_days)).isoformat(),
                        "cover_end": rc.add_months(arr, c.cover_months).isoformat(),
                        "first_month_end": rc.add_months(arr, 1).isoformat(),
                        "moq_check_end": rc.add_months(arr, c.moq_months).isoformat()}
    out["forecast"] = {"method": F.method, "hist": F.hist, "recent": _num(F.recent, 2), "year_ago": _num(F.year_ago, 2),
                       "growth": _num(F.growth, 4), "avg": _num(F.avg, 3),
                       "start": en.from_mi(F.start).isoformat() if F.start is not None else None}
    # monthly chart: actual complete months from the first loaded month; the forecast from the as-of month for the horizon
    fc_start, months = en.mi(as_of), []
    same_month = F.hist >= c.hist_months
    for i in range(P.first, fc_start + c.horizon_months + 1):
        src = F.src_month(i)
        months.append({
            "month": en.from_mi(i).isoformat(),
            "actual": _num((s.sales or {}).get(i, 0.0), 1) if i <= min(r["lc"], P.last) else None,
            "forecast": _num(F.fc(i), 2) if i >= fc_start else None,
            "source_month": en.from_mi(src).isoformat() if i >= fc_start and same_month else None,
            "source_units": _num(P.sv(s, src), 1) if i >= fc_start and same_month else None,
        })
    out["months"] = months
    spans, start = [], None                         # stock-out days as [first, last] day ranges (the chart shades them)
    for d, sh in zip(pr["day"], pr["short"]):
        if sh and start is None:
            start = d
        if not sh and start is not None:
            spans.append([start, d - 1])
            start = None
    if start is not None:
        spans.append([start, pr["day"][-1]])
    out["projection"] = None if not ok else {
        "on_hand": [_num(x, 1) for x in pr["on_hand"]], "position": [_num(x, 1) for x in pr["position"]],
        "rop": [_num(x, 1) for x in pr["rop"]], "ideal": [_num(x, 1) for x in pr["ideal"]],
        "orders": [{**o, "position": _num(o["position"], 1), "rop": _num(o["rop"], 1), "value": _num(o["value"], 0),
                    "placed_date": (as_of + timedelta(days=o["placed"])).isoformat(),
                    "arrives_date": (as_of + timedelta(days=o["arrives"])).isoformat()} for o in pr["orders"]],
        "stockout_spans": spans, "lost": _num(pr["lost"], 1), "stockout_days": pr["stockout_days"],
        "first_stockout": pr["first_stockout"],
        "first_stockout_date": (as_of + timedelta(days=pr["first_stockout"])).isoformat() if pr["first_stockout"] is not None else None,
    }
    out["survival"] = {k: (_num(v, 4) if isinstance(v, float) else v) for k, v in en.survival(P, s, c, r["lc"]).items()}
    return out


OVERRIDE_KEYS = ("grade", "moq", "mlt", "stock", "po")


def view(cat, db: Session, ws_id: int, sku: str, values: dict | None = None, overrides: dict | None = None) -> dict:
    data = engine_data(cat, ws_id)
    s0 = data["skus"].get(sku)
    if s0 is None or data["as_of"] is None:
        raise LookupError(f"SKU {sku} is not in the reorder data")
    default, c = settings_for(db, ws_id, data["as_of"], values)
    ov = {k: v for k, v in (overrides or {}).items() if k in OVERRIDE_KEYS}
    if "grade" in ov and ov["grade"] not in (None, "", "A", "B", "C"):
        raise ReorderInputError("grade must be A, B or C")
    for k in ("moq", "mlt", "stock", "po"):
        v = ov.get(k)
        if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0 or v > 1e9):
            raise ReorderInputError(f"{k} must be a number of 0 or more")
    if ov.get("mlt") is not None and ov["mlt"] > 730:
        raise ReorderInputError("mlt must be 730 days or less")
    P, s = data["P"], en.with_overrides(s0, ov)
    # the default result: saved settings on the same as-of date and projection length, without the what-if values
    base = replace(default, as_of=c.as_of, horizon_months=c.horizon_months)
    changed = bool(ov) or c != base
    row = data["inputs"][sku]
    return {
        "sku": sku, "as_of": data["as_of"].isoformat(),
        "info": {"name": row.get("product_name"), "category": row.get("category"), "sub_category": row.get("sub_category"),
                 "status": (row.get("lifecycle_status") or "").title(), "factory": row.get("factory_name"),
                 "can_be_ordered": bool(row.get("can_be_ordered")), "data_through": _iso(row.get("data_through")),
                 "planning_sheet_date": _iso(row.get("planning_sheet_date"))},
        "saved": {"grade": s0.grade, "moq": s0.moq, "mlt": s0.mlt, "cost": s0.cost, "wh": s0.wh, "store": s0.store,
                  "grn": s0.grn, "blocked": s0.blocked, "po": s0.po,
                  "stock": max(0.0, sum(float(x or 0) for x in (s0.wh, s0.store, s0.grn)) - float(s0.blocked or 0))},
        "overrides": ov, "settings": c.as_dict(), "defaults": default.as_dict(), "changed": changed,
        "current": run(P, s, c), "default": run(P, s0, base) if changed else None,
    }


# ----------------------------------------------------------------------------------------------- parity with reorder_calc.py

def _close(a, b) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return abs(float(a) - float(b)) <= 1e-6 * max(1.0, abs(float(a)))


def parity_differences(row: dict, sales: dict[date, float], as_of: date, data_start: date | None, saved: rc.Settings,
                       P: en.Data) -> list[str]:
    """What the engine (at the default settings) works out differently from reorder_calc.py for one SKU; [] = the same.
    Used by tests/test_reorder_engine.py and scripts/check_reorder_engine.py (the live data)."""
    code = row["sku_code"]
    inp, _, why, x = svc._calc(row, sales, as_of, data_start, saved)
    s = en.Sku(sku=code, grade=row.get("grade"), moq=_f(row.get("moq")),
               mlt=int(row["mlt_days"]) if row.get("mlt_days") else None, launch=_d(row.get("launch_date")),
               first=_d(row.get("first_sale_month")), cost=_f(row.get("unit_cost")), wh=_f(row.get("warehouse_qty")),
               store=_f(row.get("store_qty")), grn=_f(row.get("stock_under_grn_qty")), blocked=_f(row.get("blocked_qty")),
               po=_f(row.get("open_po_qty")), can=bool(row.get("can_be_ordered")), sales={en.mi(d): v for d, v in sales.items()})
    c = en.EngineSettings.from_saved(saved, as_of)
    r = en.evaluate(P, s, c)
    errs = []
    if r["status"] != x.calc_status:
        errs.append(f"status {x.calc_status} vs {r['status']}")
    if r["on_list"] != (bool(row.get("can_be_ordered")) and svc.is_selling(sales, as_of)):
        errs.append("on the list")
    g = why.get("growth")
    if g is not None and not _close(g, r["F"].growth):
        errs.append(f"growth {g} vs {r['F'].growth}")
    for a, b, name in zip(x.next_3_months or [None] * 3, r["next3"] if x.calc_status == "OK" else [None] * 3, ("next1", "next2", "next3")):
        if not _close(a, b):
            errs.append(f"{name} {a} vs {b}")
    if x.calc_status != "OK":
        return errs
    pairs = [("stock_position", x.stock_position, r["position"]), ("forecast_mlt", x.forecast_mlt, r["f_mlt"]),
             ("forecast_ideal_window", x.forecast_ideal_window, r["f_mlt_buf"]), ("ideal_stock", x.ideal_stock, r["ideal"]),
             ("reorder_point", x.reorder_point, r["rop"]), ("stock_at_arrival", x.stock_at_arrival, r["at_arrival"]),
             ("forecast_after_arrival", x.forecast_after_arrival, r["f_cover"]), ("needed", x.needed, r["needed"]),
             ("one_month_level", x.one_month_level, r["f1_after"]), ("cover_at_arrival", x.cover_months_at_arrival, r["cover_at_arrival"]),
             ("suggested_qty", x.suggested_qty, r["suggested"]), ("order_qty", x.order_qty, r["order_qty"])]
    # Ties: the two sum the daily forecast in a different order, so a figure that lands exactly on a threshold can differ by
    # float noise (1e-13). Those are reported as "tie: ..." and are not a difference in the rule:
    #   position equal to the reorder point / ideal stock / forecast during MLT, reorder point exactly 0. (Both round the
    #   order quantity like Excel's ROUNDUP, ceil(x - 1e-9), so a whole-unit "needed" is not a tie.)
    near = lambda a, b: abs(a - b) < 1e-6
    ties = {"order_now": near(r["position"], r["rop"]),
            "watch": near(r["position"], r["ideal"]) or near(r["position"], r["rop"]), "runs_out": near(r["f_mlt"], r["position"]),
            "never_triggers": near(r["rop"], 0.0)}
    for n, a, b in pairs:
        if not _close(a, b):
            errs.append(("tie: " if n == "order_qty" and ties["order_now"] else "") + f"{n} {a} vs {b}")
    for n, a, b in [("order_now", x.order_now, r["order_now"]), ("watch", x.watch_list, r["watch"]),
                    ("runs_out", x.stockout_before_arrival, r["runs_out"]), ("never_triggers", x.never_triggers, r["never_triggers"])]:
        if bool(a) != bool(b):
            errs.append(("tie: " if ties[n] else "") + f"{n} {a} vs {b}")
    return errs


def real_differences(errs: list[str]) -> list[str]:
    return [e for e in errs if not e.startswith("tie: ")]

"""Stock availability / reorder page for the Bagru warehouse (docs/AVAILABILITY_PLAN_V2.md).

The warehouse supplies plain facts through three mart views, imported as datasets reorder_inputs, reorder_sales_monthly and
reorder_data_quality. Everything is read through validate_select + run_readonly like every other query, and the maths is in
reorder_calc.py. The owner's settings live in the app database (reorder_settings), never in the warehouse.
"""
from __future__ import annotations

import csv
import io
from datetime import date, datetime, timezone

from sqlalchemy.orm import Session

from .. import models as m
from . import reorder_calc as rc
from .naming import q

SLUGS = {"inputs": "reorder_inputs", "sales": "reorder_sales_monthly", "dq": "reorder_data_quality"}
INPUT_COLS = ["sku_code", "product_name", "category", "sub_category", "material", "lifecycle_status", "factory_name", "grade",
              "grade_in_sheet", "list_group", "is_on_hold", "can_be_ordered", "moq", "mlt_days", "launch_date", "first_sale_month",
              "unit_cost", "warehouse_qty", "store_qty", "stock_under_grn_qty", "blocked_qty", "open_po_qty", "overdue_po_qty",
              "open_po_count", "next_po_due_date", "units_sold_12m", "stock_as_of", "data_through", "planning_sheet_date"]
DQ_COLS = ["sku_code", "product_name", "lifecycle_status", "grade_in_sheet", "moq", "mlt_days", "factory_name", "issue", "detail"]


class ReorderInputError(ValueError):
    pass


def available(cat) -> bool:
    return all(s in cat.by_slug for s in SLUGS.values())


# ----------------------------------------------------------------------------------------------- settings

def get_settings(db: Session, ws_id: int) -> rc.Settings:
    row = db.get(m.ReorderSettings, ws_id)
    s = rc.Settings()
    for k, v in ((row.values if row else None) or {}).items():
        if hasattr(s, k) and k != "review_cycle":
            setattr(s, k, type(getattr(s, k))(v))
    return s


def save_settings(db: Session, ws_id: int, user: str, values: dict) -> rc.Settings:
    s = rc.Settings()
    allowed = {k for k in s.as_dict() if k != "review_cycle"}
    unknown = set(values) - allowed
    if unknown:
        raise ReorderInputError(f"unknown setting(s): {', '.join(sorted(unknown))}")
    for k, v in values.items():
        try:
            setattr(s, k, type(getattr(s, k))(v))
        except (TypeError, ValueError) as e:
            raise ReorderInputError(f"{k} must be a number") from e
    bad = s.validate()
    if bad:
        raise ReorderInputError("; ".join(bad))
    row = db.get(m.ReorderSettings, ws_id)
    new = {k: v for k, v in s.as_dict().items() if k != "review_cycle"}
    if row is None:
        db.add(m.ReorderSettings(workspace_id=ws_id, values=new, updated_by=user, updated_at=datetime.now(timezone.utc)))
    else:
        row.values, row.updated_by, row.updated_at = new, user, datetime.now(timezone.utc)
    db.commit()
    return s


# ----------------------------------------------------------------------------------------------- reading the warehouse

def _select(cat, key: str, cols: list[str], where: str = "", params: dict | None = None, limit: int = 20000) -> list[dict]:
    from .executor import run_readonly
    from .sql_safety import validate_select

    slug = SLUGS[key]
    ds = cat.by_slug.get(slug)
    if ds is None:
        return []
    cols = [c for c in cols if c in set(ds.columns)]
    sql = f"SELECT {', '.join(q(c) for c in cols)} FROM {q(cat.schema)}.{q(slug)}"
    if where:
        sql += f" WHERE {where}"
    validate_select(sql, cat.schema, {slug}, row_limit=limit)
    res = run_readonly(sql, params or {}, cat.schema, row_limit=limit)
    return [dict(zip(res.columns, r)) for r in res.rows]


def _f(v) -> float | None:
    return None if v is None else float(v)


def _d(v) -> date | None:
    if v is None or isinstance(v, date) and not isinstance(v, datetime):
        return v
    if isinstance(v, datetime):
        return v.date()
    return date.fromisoformat(str(v)[:10])


def _iso(v) -> str | None:
    d = _d(v)
    return d.isoformat() if d else None


def load(cat) -> tuple[list[dict], dict[str, dict[date, float]], date | None, date | None]:
    """Product rows, complete-month net sales per SKU, the as-of date and the first month of data."""
    inputs = _select(cat, "inputs", INPUT_COLS)
    sales: dict[str, dict[date, float]] = {}
    data_start = None
    for r in _select(cat, "sales", ["sku_code", "month_start_date", "net_units", "is_complete_month"]):
        d = _d(r["month_start_date"])
        data_start = d if data_start is None or d < data_start else data_start
        if r["is_complete_month"]:
            sales.setdefault(r["sku_code"], {})[d] = float(r["net_units"] or 0)
    as_of = max((_d(r["stock_as_of"]) for r in inputs if r.get("stock_as_of")), default=None) \
        or max((_d(r["data_through"]) for r in inputs if r.get("data_through")), default=None)
    return inputs, sales, as_of, data_start


# ----------------------------------------------------------------------------------------------- the calculation

HORIZON_MONTHS = 14          # enough for MLT up to 365 days is not needed: MLT <= 120 days + 4 months cover + 6-month chart


def _calc(row: dict, sales: dict[date, float], as_of: date, data_start: date | None, s: rc.Settings):
    mlt = int(row["mlt_days"]) if row.get("mlt_days") else None
    horizon = max(HORIZON_MONTHS, ((mlt or 0) + s.buffer_days) // 30 + s.cover_months + 3)
    monthly, why = rc.monthly_forecast(sales, as_of, horizon, s, launch=_d(row.get("launch_date")),
                                       first_sale=_d(row.get("first_sale_month")), data_start=data_start)
    fc = rc.Forecast(monthly, as_of)
    inp = rc.SkuInput(sku_code=row["sku_code"], grade=row.get("grade"), moq=_f(row.get("moq")), mlt_days=mlt,
                      warehouse_qty=_f(row.get("warehouse_qty")) or 0.0, store_qty=_f(row.get("store_qty")) or 0.0,
                      stock_under_grn_qty=_f(row.get("stock_under_grn_qty")) or 0.0, blocked_qty=_f(row.get("blocked_qty")) or 0.0,
                      open_po_qty=_f(row.get("open_po_qty")) or 0.0, unit_cost=_f(row.get("unit_cost")))
    return inp, fc, why, rc.evaluate(inp, fc, s)


def _r(v, n=1):
    return None if v is None else round(float(v), n)


def is_selling(sales: dict[date, float], as_of: date) -> bool:
    """Currently selling = the product sold more than it returned in the last 3 complete months (the owner's list shows only
    these; the rest are listed under Data quality as 'Not currently selling')."""
    return sum(sales.get(mo, 0) for mo in rc.last_complete_months(as_of, 3)) > 0


def _row_out(row: dict, inp: rc.SkuInput, why: dict, r: rc.SkuResult) -> dict:
    ok = r.calc_status == "OK"
    return {
        "sku_code": row["sku_code"], "product_name": row.get("product_name"), "grade": row.get("grade"),
        "category": row.get("category") or "Uncategorised", "material": row.get("material") or "Unknown",
        "status": (row.get("lifecycle_status") or "").title(), "factory": row.get("factory_name"),
        "calc_status": r.calc_status,
        "order_now": ("YES" if r.order_now else "NO") if ok else None,
        "watch_list": r.watch_list, "order_qty": r.order_qty, "suggested_qty": r.suggested_qty, "order_value": _r(r.order_value, 0),
        "stock_position": _r(r.stock_position, 0) if ok else _r(rc.stock_position(inp), 0),
        "reorder_point": _r(r.reorder_point, 0), "ideal_stock": _r(r.ideal_stock, 0), "stock_at_arrival": _r(r.stock_at_arrival, 0),
        "cover_months_at_arrival": _r(r.cover_months_at_arrival, 1), "below_one_month_at_arrival": r.below_one_month_at_arrival,
        "stockout_before_arrival": r.stockout_before_arrival, "never_triggers": r.never_triggers,
        "moq": _r(inp.moq, 0), "mlt_days": inp.mlt_days, "next_3_months": [_r(x, 0) for x in r.next_3_months],
        "unit_cost": inp.unit_cost, "forecast_method": why["method"], "growth_factor": _r(why["growth"], 2),
    }


def table(cat, db: Session, ws_id: int) -> dict:
    s = get_settings(db, ws_id)
    inputs, sales, as_of, data_start = load(cat)
    if as_of is None:
        return {"as_of": None, "settings": s.as_dict(), "rows": [], "kpis": {}, "options": {}}
    rows = []
    for row in inputs:
        if not row.get("can_be_ordered") or not is_selling(sales.get(row["sku_code"], {}), as_of):
            continue
        inp, fc, why, r = _calc(row, sales.get(row["sku_code"], {}), as_of, data_start, s)
        rows.append(_row_out(row, inp, why, r))
    rows.sort(key=lambda x: (x["order_now"] != "YES", not x["stockout_before_arrival"], -(x["order_qty"] or 0), x["sku_code"]))
    yes = [x for x in rows if x["order_now"] == "YES"]
    no_cost = [x for x in yes if x["order_value"] is None]
    kpis = {
        "skus_to_order": len(yes), "units_to_order": sum(x["order_qty"] for x in yes),
        "order_value": sum(x["order_value"] or 0 for x in yes), "order_value_missing_cost": len(no_cost),
        "watch_list": sum(1 for x in rows if x["watch_list"]), "stockout_before_arrival": sum(1 for x in rows if x["stockout_before_arrival"]),
        "never_triggers": sum(1 for x in rows if x["never_triggers"]), "not_calculated": sum(1 for x in rows if x["calc_status"] != "OK"),
        "skus_checked": len(rows),
    }
    options = {k: sorted({x[k] for x in rows if x[k]}) for k in ("grade", "category", "material", "status")}
    return {"as_of": as_of.isoformat(), "stock_as_of": as_of.isoformat(),
            "data_through": _iso(next((r["data_through"] for r in inputs if r.get("data_through")), None)),
            "planning_sheet_date": _iso(next((r["planning_sheet_date"] for r in inputs if r.get("planning_sheet_date")), None)),
            "settings": s.as_dict(), "rows": rows, "kpis": kpis, "options": options}


def detail(cat, db: Session, ws_id: int, sku: str) -> dict:
    s = get_settings(db, ws_id)
    inputs, sales, as_of, data_start = load(cat)
    row = next((r for r in inputs if r["sku_code"] == sku), None)
    if row is None or as_of is None:
        raise LookupError(f"SKU {sku} is not in the reorder check")
    inp, fc, why, r = _calc(row, sales.get(sku, {}), as_of, data_start, s)
    out = _row_out(row, inp, why, r)
    out["inputs"] = {"warehouse_qty": inp.warehouse_qty, "store_qty": inp.store_qty, "stock_under_grn_qty": inp.stock_under_grn_qty,
                     "blocked_qty": inp.blocked_qty, "open_po_qty": inp.open_po_qty, "open_po_count": row.get("open_po_count"),
                     "next_po_due_date": _iso(row.get("next_po_due_date")), "overdue_po_qty": _f(row.get("overdue_po_qty")),
                     "units_sold_12m": _f(row.get("units_sold_12m"))}
    out["can_be_ordered"] = bool(row.get("can_be_ordered"))
    out["growth_note"] = why["growth_note"]
    out["as_of"] = as_of.isoformat()
    out["steps"] = None if r.calc_status != "OK" else {
        "forecast_mlt": _r(r.forecast_mlt), "forecast_ideal_window": _r(r.forecast_ideal_window), "extra_stock": _r(r.extra_stock),
        "k": r.k, "forecast_after_arrival": _r(r.forecast_after_arrival), "needed": _r(r.needed), "one_month_level": _r(r.one_month_level),
        "buffer_days": s.buffer_days, "cover_months": s.cover_months, "extra_moq_share": s.extra_moq_share}
    out["forecast_months"] = [{"month": mo.isoformat(), "units": _r(v, 0)} for mo, v in sorted(fc.monthly.items())][:9]
    history = sales.get(sku, {})
    out["history"] = [{"month": mo.isoformat(), "units": _r(v, 0)} for mo, v in sorted(history.items())]
    out["projection"] = rc.projection(inp, fc, s, r) if r.calc_status == "OK" else None
    return out


def data_quality(cat) -> list[dict]:
    out = [{k: (_iso(v) if isinstance(v, (date, datetime)) else _f(v) if k in ("moq", "mlt_days") else v) for k, v in r.items()}
           for r in _select(cat, "dq", DQ_COLS)]
    inputs, sales, as_of, _ = load(cat)
    if as_of is not None:
        for r in inputs:
            if r.get("can_be_ordered") and not is_selling(sales.get(r["sku_code"], {}), as_of):
                have = (_f(r.get("warehouse_qty")) or 0) + (_f(r.get("open_po_qty")) or 0)
                out.append({"sku_code": r["sku_code"], "product_name": r.get("product_name"), "lifecycle_status": r.get("lifecycle_status"),
                            "grade_in_sheet": r.get("grade_in_sheet"), "moq": _f(r.get("moq")), "mlt_days": _f(r.get("mlt_days")),
                            "factory_name": r.get("factory_name"), "issue": "Not currently selling",
                            "detail": f"No net sales in the last 3 complete months; {have:,.0f} units in stock and on order, left out of the reorder list"})
    return out


def export_csv(cat, db: Session, ws_id: int) -> str:
    t = table(cat, db, ws_id)
    cols = ["sku_code", "product_name", "grade", "factory", "order_qty", "order_value", "moq", "mlt_days", "stock_position",
            "reorder_point", "ideal_stock", "stock_at_arrival", "cover_months_at_arrival", "stockout_before_arrival"]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(cols)
    for x in t["rows"]:
        if x["order_now"] == "YES":
            w.writerow([x.get(c) for c in cols])
    return buf.getvalue()

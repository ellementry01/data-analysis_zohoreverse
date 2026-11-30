"""Single-SKU availability dashboard: the engine (reorder_engine.py, a port of the prototype engine.js) must equal
reorder_calc.py at the default settings for every SKU, plus the projection, the survival check and the endpoints."""
import random
from datetime import date

import pytest

from app.services import reorder_calc as rc, reorder_engine as en, reorder_sku as sku_svc
from conftest import api, upload_csv

AS_OF = date(2026, 11, 27)


def _months(first: date, n: int) -> list[date]:
    return [rc.add_months(first, i) for i in range(n)]


def _random_skus(seed: int, n: int, months: list[date]) -> tuple[list[dict], dict[str, dict[date, float]]]:
    """SKUs like the warehouse's: steady, seasonal, new, dead, net-returns months, missing grade / MOQ / MLT, odd stock."""
    rnd = random.Random(seed)
    rows, sales = [], {}
    for j in range(n):
        code = f"SKU{seed}{j:04d}"
        kind = rnd.choice(["steady", "seasonal", "new", "dead", "lumpy", "launch_future"])
        launch = None
        if kind == "new":
            launch = months[-rnd.randint(1, 11)]
        elif kind == "launch_future":
            launch = rc.add_months(months[-1], 2)
        elif rnd.random() < 0.3:
            launch = months[rnd.randint(0, len(months) - 1)]
        base = rnd.choice([0.3, 2, 7, 25, 80, 300])
        per = {}
        for i, mo in enumerate(months):
            if launch and mo < rc.month_start(launch):
                continue
            if kind == "dead" and i > len(months) - 6:
                v = 0
            elif kind == "seasonal":
                v = base * (1 + 0.8 * (mo.month in (10, 11, 12))) * rnd.uniform(0.5, 1.5)
            elif kind == "lumpy":
                v = rnd.choice([0, 0, 0, base * 5])
            else:
                v = base * rnd.uniform(0.6, 1.4)
            v = round(v) if rnd.random() < 0.7 else round(v, 2)
            if rnd.random() < 0.04:
                v = -rnd.randint(1, 5)                 # a month whose returns exceeded its sales
            if v != 0 or rnd.random() < 0.5:
                per[mo] = float(v)
        sales[code] = per
        rows.append({
            "sku_code": code, "grade": rnd.choice(["A", "B", "C", "A", "B", "C", None, "AA"]),
            "moq": rnd.choice([None, 0, 12, 50, 100, 100, 200, 500, 1000, 7]),
            "mlt_days": rnd.choice([None, 0, 15, 30, 45, 45, 60, 90, 120]),
            "launch_date": launch, "first_sale_month": min(per) if per and rnd.random() < 0.8 else None,
            "unit_cost": rnd.choice([None, 0, 85.5, 272, 1200]),
            "warehouse_qty": rnd.choice([0, 3, 40, 133, 600, 5000]), "store_qty": rnd.choice([None, 0, 4]),
            "stock_under_grn_qty": rnd.choice([None, 0, 10]), "blocked_qty": rnd.choice([None, 0, 2, 50]),
            "open_po_qty": rnd.choice([None, 0, 0, 100, 250]), "can_be_ordered": rnd.random() < 0.85,
        })
    return rows, sales


@pytest.mark.parametrize("as_of", [AS_OF, date(2026, 10, 31), date(2026, 11, 1), date(2026, 2, 28), date(2026, 12, 31)])
@pytest.mark.parametrize("saved", [rc.Settings(), rc.Settings(buffer_days=45, extra_moq_share=0.25, k_a=0.1, k_b=0.6, k_c=1.0,
                                                               cover_months=6, growth_min=0.8, growth_max=1.5)])
def test_engine_equals_reorder_calc_for_every_sku_at_the_default_settings(as_of, saved):
    months = [m for m in _months(date(2024, 4, 1), 34) if rc.month_end(m) <= as_of]
    rows, sales = _random_skus(as_of.toordinal() % 97, 300, months)
    P = en.Data.from_sales(sales)
    data_start = months[0]
    bad, ties = {}, 0
    for row in rows:
        errs = sku_svc.parity_differences(row, sales[row["sku_code"]], as_of, data_start, saved, P)
        ties += len(errs) - len(sku_svc.real_differences(errs))
        if sku_svc.real_differences(errs):
            bad[row["sku_code"]] = errs
    assert not bad, f"{len(bad)} of {len(rows)} SKUs differ: {list(bad.items())[:5]}"
    assert ties <= 3                     # float ties on a threshold only (see parity_differences)


def test_roundup_ignores_float_noise_like_excel():
    assert en.roundup(111.0000000001) == 111         # MEKEA3270 on 26 Nov 2026: the Excel model orders 111
    assert en.roundup(110.4) == 111 and en.roundup(111.0) == 111 and en.roundup(0.0) == 0


# ----------------------------------------------------------------------------------------------- engine behaviour

def _flat(units: float, n: int = 24, first: date = date(2024, 11, 1)) -> dict[int, float]:
    return {en.mi(m): units for m in _months(first, n)}


def test_forecast_copies_the_same_month_last_year_times_growth():
    sales = _flat(30.0)
    sales[en.mi(date(2025, 12, 1))] = 90.0
    for m in (date(2026, 8, 1), date(2026, 9, 1), date(2026, 10, 1)):
        sales[en.mi(m)] = 45.0                             # last 3 months 135 vs 90 a year earlier: growth 1.5
    P = en.Data(min(sales), max(sales))
    s = en.Sku("X", grade="A", moq=100, mlt=45, sales=sales, first=date(2024, 11, 1), wh=500)
    c = en.EngineSettings(as_of=AS_OF)
    r = en.evaluate(P, s, c)
    F = r["F"]
    assert F.method == "Same month last year x growth" and F.growth == pytest.approx(1.5)
    assert F.fc(en.mi(date(2026, 12, 1))) == pytest.approx(135)          # Dec 2025 x 1.5
    assert F.src_month(en.mi(date(2026, 12, 1))) == en.mi(date(2025, 12, 1))
    # Nov 2027 is 13 months after the last complete month (Oct 2026): it copies Nov 2025, not the unfinished Nov 2026
    assert F.src_month(en.mi(date(2027, 11, 1))) == en.mi(date(2025, 11, 1))
    c2 = en.EngineSettings(as_of=AS_OF, growth_max=1.2)
    assert en.evaluate(P, s, c2)["F"].growth == pytest.approx(1.2)


def test_projection_orders_arrive_after_the_mlt_and_stock_never_goes_below_zero():
    sales = _flat(30.0)
    P = en.Data(min(sales), max(sales))
    s = en.Sku("X", grade="B", moq=50, mlt=30, sales=sales, first=date(2024, 11, 1), wh=10)
    c = en.EngineSettings(as_of=AS_OF, horizon_months=12)
    r = en.evaluate(P, s, c)
    assert r["order_now"] and r["runs_out"]
    pr = en.project(P, s, c, r)
    assert pr["orders"][0]["placed"] == 0 and pr["orders"][0]["arrives"] == 30
    assert all(o["arrives"] - o["placed"] == 30 for o in pr["orders"])
    assert min(pr["on_hand"]) >= 0
    assert pr["first_stockout"] is not None and pr["first_stockout"] <= 30 and pr["lost"] > 0
    assert len(pr["day"]) == (rc.add_months(AS_OF, 12) - AS_OF).days + 1
    # after the first order lands, the rule keeps the SKU in stock
    assert not any(pr["short"][31:])


def test_open_po_arrives_after_the_open_po_days_setting():
    sales = _flat(30.0)
    P = en.Data(min(sales), max(sales))
    s = en.Sku("X", grade="A", moq=50, mlt=60, sales=sales, first=date(2024, 11, 1), wh=5, po=300)
    for days, lands in ((0, 60), (10, 10)):
        c = en.EngineSettings(as_of=AS_OF, horizon_months=6, open_po_days=days)
        pr = en.project(P, s, c, en.evaluate(P, s, c))
        jump = next(d for d in range(1, len(pr["on_hand"])) if pr["on_hand"][d] > pr["on_hand"][d - 1] + 100)
        assert jump == lands


def test_survival_verdict_in_months_of_own_sales():
    sales = _flat(20.0)                                     # 20 a month
    P = en.Data(min(sales), max(sales))
    c = en.EngineSettings(as_of=AS_OF)
    s = en.Sku("X", grade="A", moq=40, mlt=30, sales=sales, first=date(2024, 11, 1))
    v = en.survival(P, s, c, en.last_complete(AS_OF))
    assert v["avg_sales"] == pytest.approx(20)
    mm, ml, bm = 2.0, 30 / 30.44, 30 / 30.44
    assert v["ideal_months"] == pytest.approx(ml + bm + 0.5 * mm)
    assert v["peak_months"] == pytest.approx(max(max(0, bm + (0.5 - 0.3) * mm) + mm, 4))
    assert v["highest_months"] == pytest.approx(4) and v["verdict"] == "Ideal"
    big = en.survival(P, en.Sku("X", grade="C", moq=400, mlt=30, sales=sales, first=date(2024, 11, 1)), c, en.last_complete(AS_OF))
    assert big["moq_months"] == pytest.approx(20) and big["verdict"] == "Remove" and big["why"] == "One MOQ lasts more than the max"
    # the minimum sales a month that keep this MOQ within the limits really give those verdicts
    for lim, key, want in ((5, "min_sales_ideal", "Ideal"), (12, "min_sales_keep", "Above ideal")):
        need = big[key]
        sk = en.Sku("X", grade="C", moq=400, mlt=30, sales=_flat(need * 1.0001), first=date(2024, 11, 1))
        assert en.survival(en.Data(min(sk.sales), max(sk.sales)), sk, c, en.last_complete(AS_OF))["verdict"] in (want, "Ideal")
    assert en.survival(P, en.Sku("X", grade="A", moq=None, mlt=30, sales=sales), c, en.last_complete(AS_OF))["verdict"] == "Fix data"
    assert en.survival(P, en.Sku("X", grade="A", moq=10, mlt=30, sales={}), c, en.last_complete(AS_OF))["verdict"] == "No sales"


def test_what_if_stock_replaces_warehouse_store_grn_and_blocked():
    s = en.Sku("X", grade="A", moq=10, mlt=10, wh=100, store=5, grn=5, blocked=20, po=7)
    e = en.with_overrides(s, {"stock": 40, "grade": "C", "mlt": 20.0})
    assert (e.wh, e.store, e.grn, e.blocked, e.po, e.grade, e.mlt) == (40, 0, 0, 0, 7, "C", 20)
    assert s.wh == 100                                       # the saved values are untouched


# ----------------------------------------------------------------------------------------------- endpoints

INPUTS = """sku_code,product_name,category,lifecycle_status,grade,can_be_ordered,moq,mlt_days,launch_date,first_sale_month,unit_cost,warehouse_qty,store_qty,stock_under_grn_qty,blocked_qty,open_po_qty,stock_as_of,data_through
AAA1,Tea jar,Kitchenware,CONTINUED,A,true,100,45,2024-01-01,2024-01-01,272,20,0,0,0,0,2026-11-27,2026-11-26
BBB2,Vase,Decor,CONTINUED,C,true,500,60,2024-01-01,2024-01-01,100,900,0,0,0,0,2026-11-27,2026-11-26
CCC3,Bowl,Kitchenware,CONTINUED,,true,50,45,2024-01-01,2024-01-01,50,10,0,0,0,0,2026-11-27,2026-11-26
DDD4,Old mug,Kitchenware,DISCONTINUED,B,false,50,45,2024-01-01,2024-01-01,50,10,0,0,0,0,2026-11-27,2026-11-26
"""


def _sales_csv() -> str:
    lines = ["sku_code,month_start_date,net_units,is_complete_month"]
    for mo in _months(date(2024, 11, 1), 25):
        done = "true" if mo < date(2026, 11, 1) else "false"
        lines += [f"AAA1,{mo},30,{done}", f"BBB2,{mo},4,{done}", f"CCC3,{mo},10,{done}", f"DDD4,{mo},0,{done}"]
    return "\n".join(lines) + "\n"


@pytest.fixture()
def reorder_ws(client, workspace):
    ws = workspace["id"]
    upload_csv(client, ws, "reorder_inputs.csv", INPUTS, name="reorder_inputs")
    upload_csv(client, ws, "reorder_sales_monthly.csv", _sales_csv(), name="reorder_sales_monthly")
    upload_csv(client, ws, "reorder_data_quality.csv", "sku_code,issue,detail\nCCC3,No grade,x\n", name="reorder_data_quality")
    sku_svc.clear_cache()
    yield ws
    sku_svc.clear_cache()


def test_sku_view_at_defaults_equals_the_stock_availability_page(client, reorder_ws):
    page = {r["sku_code"]: r for r in client.get(api(reorder_ws, "/reorder")).json()["rows"]}
    r = client.post(api(reorder_ws, "/reorder/sku-view/AAA1"), json={})
    assert r.status_code == 200, r.text
    v = r.json()
    cur = v["current"]
    assert v["changed"] is False and v["default"] is None and v["as_of"] == "2026-11-27"
    assert cur["status"] == "OK" and cur["order_now"] is True and cur["order_now"] == (page["AAA1"]["order_now"] == "YES")
    assert cur["order_qty"] == page["AAA1"]["order_qty"]
    assert round(cur["rop"]) == page["AAA1"]["reorder_point"] and round(cur["ideal"]) == page["AAA1"]["ideal_stock"]
    assert v["saved"]["grade"] == "A" and v["saved"]["moq"] == 100 and v["info"]["name"] == "Tea jar"
    p = cur["projection"]
    assert len(p["on_hand"]) == (rc.add_months(date(2026, 11, 27), 24) - date(2026, 11, 27)).days + 1
    assert p["orders"][0]["placed_date"] == "2026-11-27" and p["orders"][0]["arrives_date"] == "2027-01-11"
    assert cur["survival"]["verdict"] in ("Ideal", "Above ideal", "Remove")
    months = {m["month"]: m for m in cur["months"]}
    assert months["2026-10-01"]["actual"] == 30 and months["2026-11-01"]["actual"] is None
    assert months["2026-12-01"]["forecast"] == pytest.approx(30) and months["2026-12-01"]["source_month"] == "2025-12-01"


def test_changed_settings_and_what_if_return_the_default_result_too(client, reorder_ws):
    v = client.post(api(reorder_ws, "/reorder/sku-view/BBB2"),
                    json={"settings": {"k_c": 0.2, "horizon_months": 12}, "overrides": {"moq": 50}}).json()
    assert v["changed"] is True and v["settings"]["k_c"] == 0.2 and v["defaults"]["k_c"] == 0.7
    assert v["default"]["k"] == 0.7 and v["current"]["k"] == 0.2
    assert len(v["default"]["projection"]["on_hand"]) == len(v["current"]["projection"]["on_hand"])   # same horizon
    assert v["saved"]["moq"] == 500 and v["overrides"] == {"moq": 50}
    # nothing was saved
    assert client.get(api(reorder_ws, "/reorder/settings")).json()["k_c"] == 0.7
    no_grade = client.post(api(reorder_ws, "/reorder/sku-view/CCC3"), json={}).json()["current"]
    assert no_grade["status"] == "No grade (A, B or C)" and no_grade["projection"] is None
    fixed = client.post(api(reorder_ws, "/reorder/sku-view/CCC3"), json={"overrides": {"grade": "B"}}).json()["current"]
    assert fixed["status"] == "OK" and fixed["projection"] is not None


def test_sku_index_flags_for_the_step_through_filter(client, reorder_ws):
    d = client.post(api(reorder_ws, "/reorder/sku-index"), json={}).json()
    by = {x["sku"]: x for x in d["skus"]}
    assert set(by) == {"AAA1", "BBB2", "CCC3", "DDD4"}
    assert by["AAA1"]["on_list"] and by["AAA1"]["order_now"]
    assert by["BBB2"]["moq_flag"] and not by["BBB2"]["order_now"]          # 500 units at 4 a month
    assert not by["CCC3"]["ok"] and by["CCC3"]["on_list"]
    assert not by["DDD4"]["on_list"]
    page = client.get(api(reorder_ws, "/reorder")).json()["rows"]
    assert {r["sku_code"] for r in page} == {x["sku"] for x in d["skus"] if x["on_list"]}
    assert d["defaults"]["buffer_days"] == 30 and d["defaults"]["as_of"] == "2026-11-27"


def test_sku_view_refuses_bad_input(client, reorder_ws):
    post = lambda path, body: client.post(api(reorder_ws, path), json=body)
    assert post("/reorder/sku-view/NOPE", {}).status_code == 404
    assert post("/reorder/sku-view/AAA1", {"settings": {"k_a": 9}}).status_code == 422
    assert post("/reorder/sku-view/AAA1", {"settings": {"horizon_months": 60}}).status_code == 422
    assert post("/reorder/sku-view/AAA1", {"settings": {"nonsense": 1}}).status_code == 422
    assert post("/reorder/sku-view/AAA1", {"settings": {"as_of": "1999-01-01"}}).status_code == 422
    assert post("/reorder/sku-view/AAA1", {"overrides": {"grade": "Z"}}).status_code == 422
    assert post("/reorder/sku-view/AAA1", {"overrides": {"moq": -5}}).status_code == 422
    assert post("/reorder/sku-index", {"settings": {"growth_min": 1.0, "growth_max": 1.0}}).status_code == 200


def test_sku_view_needs_the_reorder_datasets(client, workspace):
    assert client.post(api(workspace["id"], "/reorder/sku-view/AAA1"), json={}).status_code == 409

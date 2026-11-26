# Stock availability and reorder: plan v2 (18 Nov 2026)

Replaces the 60-day rule in `AVAILABILITY_PLAN.md` (sections 1, 3, 4, 6). The owner's rules (forecast, stock position, ideal stock, order trigger, order quantity, checks, layout) are the spec.

**Status (18 Nov 2026): built and running on the branch `stock-availability`; not committed, not merged.** Owner's answers (18 Nov): warehouse (Bagru) only; sales = all retail sales, net of returns, every channel except B2B orders to a business (franchise, shop-in-shop and stores count because that stock also goes through the warehouse). Defaults I used where the owner has not answered yet: stock under GRN = 0 and blocked qty = 0 (no data source loaded; the page says so), unknown-channel sales and Blinkit credit notes left out (setting `reorder.excluded_channels`), data as of 15 Sep 2026. Built: warehouse 2.19 (`sql/270_reorder.sql`, three `mart.v_reorder_*` views, 7 warehouse tests), app calculation (`reorder_calc.py`, 20 tests including the worked example), settings table (migration 0008), API (`/api/workspaces/{id}/reorder`), page `/w/34/reorder`, and the button on the Stock dashboard. Live warehouse rebuilt (backup `backups/ellementry_dw_2026-11-18_1308.dump`). Not done: docs 01 and 08, committing, unknown-grade handling (grades AA and CC are read as A and C), the first-week review of the numbers with the team.

## 1. What is reused and what is replaced

| From the 14 Nov work (branch `stock-availability`) | Fate |
|---|---|
| Reorder-sheet loader, contract, `raw` and `stg` tables, `core.dim_product_planning` (grade, MOQ, MLT, factory, launch date) | **Keep.** Grade, MOQ and MLT come from here |
| Migration 260 settings (transit 15 days, 60-day rule, overstock x3) | **Replace** by the new settings (section 4) |
| `mart.v_stock_availability` (60-day rule) | **Replace** by two plain-fact views (section 3); no formulas in SQL |
| App dataset, six metrics, generic dashboard widgets | **Replace** by a dedicated page, because settings must be editable and the formulas need monthly maths |
| "Check availability" button on the Stock dashboard | **Keep** (points to the new page) |

## 2. Where each input comes from

| Input | Source in the warehouse | Gap |
|---|---|---|
| Forecast: units sold per SKU per month | `mart.v_net_sales_daily` (units_sold, units_returned), from Apr 2025 | Which channels count (decision D2) |
| Warehouse stock | `mart.v_stock_position_latest`, `CENTRAL_WAREHOUSE` (Bagru), 15 Sep 2026 | Stock is month-end/fixed date, not daily |
| Store stock | same view, `OWN_STORE` + `POPUP_STORE` | Partner consignment and FBA: in or out (D1) |
| Stock under GRN | **Not loaded as a number.** `raw.erp_purchase_order.pendingongrn` exists | D3 |
| Blocked qty | **Not in any loaded file** | D4 (treated as 0 until supplied) |
| Open PO qty | `mart.v_open_purchase_orders.pending_qty`, with `due_date` and `days_overdue` | Under-GRN may double count PO pending (D3) |
| Grade, MOQ, MLT, factory | `core.dim_product_planning` (12 Nov sheet; empty on the transform until it is run) | 15 products missing MLT or MOQ today |
| Cost, category, material, status | `core.dim_product` (current_cost, category, material, lifecycle_status) | Some cost missing: shown as "cost missing", not 0 |

**The date everything is computed from is the stock "as of" date (15 Sep 2026 today), not the calendar date.** Sales also end 15 Sep, so "last 3 complete months" = Jun-Aug 2026, compared with Jun-Aug 2025. The page shows this date in its header. A monthly data refresh (known gap) makes it current.

## 3. Warehouse changes (schema 2.19, tried on a trial copy first, live only after a backup)

1. **`mart.v_reorder_sales_monthly`**: SKU x month x units sold (net of returns, or gross: D2), months from Apr 2025, continued trading products only.
2. **`mart.v_reorder_inputs`**: one row per continued SKU: grade, MOQ, MLT, factory, category, material, status, launch date, cost, warehouse stock, store stock, under-GRN, blocked, open PO qty, nearest PO due date, stock as-of date, and the data-quality flags (missing grade/MOQ/MLT, MOQ 0 or text, no sales in 12 months).
3. **`mart.v_reorder_dq_pos`**: open POs whose due date has passed.
4. Discontinued and hold SKUs are excluded from ordering but listed in the data-quality view.
5. Warehouse tests for the views. Drop the migration-260 settings that no longer apply.

Definitions stay in the warehouse (money excludes GST, missing = "no data"); the formulas below live in the app.

## 4. App changes (workspace 34)

**Calculation service** `backend/app/services/reorder.py`: pure functions, no database inside, one function per step:
- growth factor (clamped 0.5 to 2.0; 1 when last year's 3 months are 0 or missing); forecast for a month = same month last year x growth; SKUs with under 12 months of history = average monthly sales since launch; days-based forecasts spread each month evenly over its days.
- stock position, ideal stock, reorder point (k = 0.3 / 0.5 / 0.7 by grade A / B / C), order now, watch list.
- stock at arrival, needed, order quantity (larger of MOQ and needed, rounded up, never negative).
- checks: months of cover at arrival, below 1 month, stockout before arrival, never triggers.
- 6-month projected stock series for the detail chart, with the order date and arrival date.

**Settings** (buffer 30 days, extra stock 50% of MOQ, k per grade, target cover 4 months, growth limits 0.5 / 2.0): stored in the app database per workspace, editable by workspace admins on the page, changes logged. Defaults are the values you gave. Review cycle (weekly) is shown as a label and used by the data-freshness notice.

**API** (read-only on the warehouse, through the existing read-only guard and the `ellementry_metrics` role):
- `GET /workspaces/34/reorder` (table + KPI totals, filters), `GET .../reorder/{sku}` (detail and projection), `GET/PUT .../reorder/settings`, CSV/Excel export for placing orders.

**Page** `Stock availability` (layout as you specified):
1. KPI tiles: SKUs to order this week, units to order, order value (units x cost), watch list, will run out before arrival, never trigger.
2. Reorder table, "Order now = YES" first; all columns you listed plus the next 3 months' forecast; filters Grade, Category, Material, Order now, Status. Clicking a number shows the formula with that SKU's inputs (traceable).
3. SKU detail: 6-month projected stock line with Ideal stock, Reorder point and 1-month lines, order and arrival dates marked.
4. Data-quality list.
5. Settings panel (admins), and the "Check availability" button on the Stock dashboard.

Ask AI: not in the first release (the numbers come from a service, not from the semantic layer). Option for later: expose the final table as a dataset so Ask AI can answer "what do we order from factory X?".

## 5. Testing

- **Your worked example is a unit test** (Grade A, MOQ 200, MLT 60, forecast 300/240/210/210/240/270, stock position 780): ideal 850, reorder point 790, order now YES, stock at arrival 240, needed 690, order quantity 690, cover 1.1 months.
- Further unit tests: growth clamp and the zero/missing fallback, new SKU under 12 months, part-month day spreading, MOQ larger than needed, stock position above ideal (watch list vs OK), never triggers (reorder point <= 0), stockout before arrival, negative values never shown.
- Check 5 to 10 real SKUs by hand against the warehouse numbers; compare with the team's 12 Nov sheet and explain differences (the sheet uses a different rule).
- Backend suite and frontend typecheck/build; check the page in the browser without AI calls.

## 6. Order of work

1. Owner answers D1 to D5 below.
2. Re-create the trial warehouse from the 17 Nov backup; build views; tests; check the numbers.
3. Back up, apply to the live warehouse (`dw.py backup`, transform, reconcile, agents).
4. Calculation service and tests, then API, then the page and button.
5. Browser check, docs (01, 08, 09, warehouse README), branch sign-off, merge.

## 7. Decisions needed from the owner

- **D1 Store stock:** own stores and pop-ups only, or also partner consignment (25,652 units) and Amazon FBA (2,703)? Counting them raises stock position a lot.
- **D2 Sales for the forecast:** which channels (the 14 Nov choice was everything except B2B bulk, export and unknown), and units sold net of returns or gross?
- **D3 Stock under GRN:** goods received but not yet booked into stock. Today only the PO "pending on GRN" quantity exists. Use that, or supply a report? And is it already inside Open PO qty (double count)?
- **D4 Blocked qty:** no source is loaded. Treat as 0 for now, or supply the ERP blocked / QC-hold stock report?
- **D5 Data date:** build on 15 Sep 2026 data now, or load the November stock, PO and sales exports first so the first numbers are current?

Also confirm: the order date is the as-of date (today), and arrival = order date + MLT.

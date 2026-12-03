# 08 — Ellementry warehouse and its connection (workspace 34)

*Updated 3 Dec 2026 to schema 2.32: version table 2.21-2.32; new section "Stock views (2.24-2.32)"; stock rules (warehouse-only stock value, platform and DFAL stock kept apart, franchise stock from the franchise ERP); roles and `dw_owner` (2.31); `v_stock_by_date` and the Stock dashboard's stock-date and stock-group filters (2.32); daily stock snapshots since 25 Nov 2026; D-073 and D-080 answered. Sections not named here are as of 12 Nov 2026.*

*Updated 2026-11-12: schema 2.17 (warehouse review), ten dashboards (Stock and Fulfilment COO-ready), backups in the project's `backups/` folder.*

## Where things are
- **Warehouse code:** `warehouse/` in this repo (moved from `ellementry_source_code/ellementry_data/ellementry_dw` on 2026-10-22, history kept).
  - Read its `README.md`. Business documents are in `warehouse/docs/`: the PRD, the rules register, the data model, and the **issue log** (`ISSUE_LOG.md` plus `Data_Issues_and_Doubts_Log_2026-10-30.xlsx`, with sheets Summary / Solved (how) / Unsolved (what is needed)).
- **Source exports:** `exports/`, outside git because they hold customer data.
  - One canonical copy per source and period, listed in `MANIFEST.tsv` (file, as-of date, sha256, rows, period, original name). Folders: `transactional/`, `snapshots/` (stock reports, including `stock_month_end`), `master/`, `returns/`, `fulfilment/`, `sellout/`, `state/`, and `_inbox/` for new files.
  - `_originals/` holds every distinct original export as received, with sha256 in `ORIGINALS.tsv`; ERP downloads are in `_originals/erp_2026-11-02/`. The loader never reads this folder.
  - Normalised files (Blinkit/Instamart sell-out, GRN register) have a `NORMALISE_LOG.tsv` next to them.
- **Working reports:** `reports/` (not in git): `S2_mrp_differences_by_location.csv`, `bagru_unexplained_stock.csv`, `bagru_unexplained_stock_explained.csv`.
- **Database:**
  - PostgreSQL 18 on the host (`postgresql-x64-18`, port 5432), database **`ellementry_dw`**, **schema 2.32** (3 Dec 2026; `meta.schema_version`).
  - Admin login: `warehouse/.env` → `ADMIN_DATABASE_URL`, read by `dw.py`. Never print it; never ask the user for it.
- **Other databases on the server:**
  - `ellementry_dw_trial`: a full copy; every migration and load is tried here first.
  - `dw_test_po`: the disposable, loaded test database (see 07).
- **Backups:** `backups/ellementry_dw_<date>_<time>.dump` in the project folder, taken by `python dw.py backup` before every change (latest 3 Dec 2026, schema 2.32). The app's own database is dumped there too (`ellementry_analytics_<date>.dump`, see 07).

## Layers (one-way flow)
`exports → raw (exact text, contract-checked) → stg (typed) → core (dims, facts, stock ledger) → quality gate → coverage → mart`

- The `mart` views carry the business definitions.
- Ellementry Analytics reads **only `mart`**, through the read-only role `ellementry_metrics`. Its password is `ELLEMENTRY_CONN_ELLEMENTRY_PASSWORD` in `analytics/backend/.env` on this laptop (since 18 Nov 2026, see 09 'NEW LAPTOP'); on the server it comes from Vault `ellementry/app` (SERVER_SETUP 5.6).
- New mart views get SELECT for that role through `dw_owner`'s default privileges.
- **Roles in code (2.31, `warehouse/sql/995_roles.sql`, security review S7):** `ellementry_metrics` may connect and read `mart` only; `ellementry_app` keeps the `app` schema; PUBLIC loses CONNECT and the warehouse schemas. Every warehouse object is owned by `dw_owner`; the transform runs `SET ROLE dw_owner` when that is safe. Run 995 again (as a superuser) after any migration applied as `postgres`.
- Contracts are in `loader/contracts/*.json`, with layouts TABLE or STOCK_PIVOT. Loads go through `load_manifest.py`. Platform workbooks are normalised first: `loader/normalise_platform_sales.py` (Blinkit/Instamart) and `loader/normalise_grn_register.py` (ERP MRN Register).
- Settings that change behaviour are in `meta.pipeline_setting`: the period, `po_document_remark_confirmed=true` (BR-031), `goods_receipt_location=BAGRU_WH` (BR-032), and `partner_list_complete=false`.

## Data loaded (live, 2026-11-02)

**Period.** `prototype_period_start` / `_end` = **1 Apr 2025 – 15 Sep 2026** (BR-020). The stock report of 31 Mar 2025 is admitted as opening stock (BR-033).

| Source | Core rows |
|---|---|
| ERP retail + domestic sales (FY 25-26, FY 26-27) | 119,409 invoice lines |
| ERP retail + domestic returns | 18,788 lines |
| ERP stock transfers out / in | 38,064 lines |
| ERP pending PO (with `Document Remark`; exports dated 26 Sep 2026) | 5,895 PO lines |
| **ERP MRN Register (goods receipts, 2.14)** | 5,936 GRN lines (1,457 receipts) |
| ERP stock reports: **19 days** (31 Mar 2025, every month-end to 31 Aug 2026, 15 Sep 2026) | 95,948 rows |
| Product master (Final Master Sep 2026 + ERP item master 13 Oct 2026) | 4,513 products |
| WMS dispatch (this is the OMS report) | 45,246 shipments |
| Blinkit / Instamart sell-out, normalised | 6,867 rows |
| Amazon FBA customer returns (reasons) | 3,499 lines |
| **Amazon seller-fulfilled returns (self-shipped orders, 2.17)** | 1,877 lines, 2,078 units |
| **ERP Document Wise Stock Movement (whole period, all locations, 2.17)** | 14,478 product x document rows |

**Reconciliation.** `reconcile.py` recomputes totals from the files with pandas. **28 of 28 checks agree to the paisa** on the trial and live databases after every change. The DQ gate adds `grn_rows_reconcile` (ERROR) and `grn_unknown_product_or_supplier` (WARN) for the GRN register.

**Key figures.**
- Stock at cost on 15 Sep 2026: **₹3.86 Cr**; slow stock (no sale for 180+ days): ₹53.2 L.
- Instamart: 6,494 units sold (sell-out); ₹90.8 L invoiced to its accounts; about 3,229 units rebuilt at Instamart (no opening balance).
- Supplier lead time: **87.4 days** on 2,988 receipt lines (real GRN dates).
- Bagru stock check, whole period: "arrived without a document" is 54,541 units (was 1,44,152 before 2.14) and "left without a document" is 100,425 units (was 131,654).

## Schema history (one line each; details in `warehouse/README.md` and the migrations in `warehouse/sql/`)
| Version | Migration | What changed |
|---|---|---|
| 2.3 | 110 | PO Document Remark stored; first full load (22 Oct) |
| 2.4 | 120 | ERP item master fills categories and MRPs; courier groups; tracked-channel RTO and delivery; transfers to FBA split from own locations; `v_purchase_order_lines` |
| 2.5 | 130 | WMS shipments link to ERP bills by Extern Order No, then AWB |
| 2.6 | 140 | A bill is its number within a financial year (recovered ₹26.1 L of FY 25-26 retail) |
| 2.7 | 150 | Exact SKU quantities for multi-SKU dispatch rows |
| 2.8 | 160 | Stock at cost (`current_cost`); the higher MRP wins; category from the ERP item master, else Uncategorised; Ellementry International = B2C export |
| 2.9 | 170 | Goods receipts arrive at Bagru (BR-032) |
| 2.10 | 180 | BR-031 confirmed: PO remark "Purchase" vs "Return" decides purchase vs return-inward |
| 2.11 | 190 | Month-end stock history; month-by-month stock check (`v_stock_movement_check`, step `45_stock_check.sql`) |
| 2.12 | 200 | PO export dates recorded (26 Sep 2026); Instamart July 2025 shifted-rows fix |
| 2.13 | 210 | Amazon return reasons (`v_return_reasons`); `v_slow_stock`; `v_partner_stock_monthly`; cover bands and cost in `v_days_of_cover`; BR-034 Instamart accounts |
| 2.14 | 220 | ERP GRN register: `core.fact_grn_line`; receipts in the stock ledger and lead time come from it when loaded |
| 2.15 | 230 | Store status sheet: 12 franchise accounts and Shoppers Stop (SIS) are sale-or-return partners with partner stock locations (BR-035); own stores' running / closed status |
| 2.17 | 250 | Warehouse review (12 Nov 2026): Amazon seller-fulfilled returns in `fact_return_reason_line` (channel Amazon self-ship; 521 of 2,078 units not delivered); ERP Document Wise Stock Movement in `core.fact_erp_document_movement` and `mart.v_unexplained_stock_by_document` (86,832 units net gap per product, 59,450 explained by scrap / adjustment / sub-contractor / supplier-return documents, 27,382 remain); `v_partner_stock_monthly.min_opening_qty` and `closing_qty_at_least` (Instamart at least 4,770 units on 15 Sep 2026); Titan, Culver Max, Expo Digital and Natures Basket classified as B2B (unclassified Rs 5.89 Cr -> Rs 2.17 Cr); gaps G-001, G-021, G-027 closed |
| 2.16 | 240 | Agent runner (Phase 7): rules STK-A01 stock-out with demand, STK-A02 low cover, OPS-A02 PO overdue in `insight.alert_rule`; `insight.alert_event` gains severity, identity_key (one open event per condition), document_ref, details, last_seen; thresholds in `meta.pipeline_setting`; views `mart.v_agent_alerts`, `v_agent_rules`, `v_agent_runs` |
| 2.18 | 260 | Stock availability (60-day rule), superseded by 2.19; reorder planning sheet loader and `core.dim_product_planning` kept |
| 2.19 | 270 | Reorder check: `mart.v_reorder_sales_monthly`, `v_reorder_inputs`, `v_reorder_data_quality` (Bagru only; page `/w/34/reorder`) |
| 2.20 | 280 | Daily Expand export sources: Stock Listing (`core.fact_stock_status`, `mart.v_stock_status_latest`; reorder blocked qty = unusable + allocated, company-wide), Goods InTransit (`core.fact_goods_in_transit`, `mart.v_goods_in_transit`, shown only), Pending PO in Expand's layout (`ERP_PENDING_PO`, feeds open POs); Purchase GRN, Issue to / Receipt from Channel and Product Master List loaded raw only. Period end = `yesterday` (snapshots of the next morning kept) |
| 2.21 | 290 | Kiranakart = Zepto (channel ZEPTO, CONSIGN_ZEPTO, inactive); Blink Commerce = Blinkit (sale-or-return, CONSIGN_BLINKIT); ZEPTO added to `reorder.excluded_channels` (reorder scope unchanged) |
| 2.22 | 300 | Blinkit counts in the reorder sales like Instamart (owner, 27 Nov 2026); Zepto stays out |
| 2.23 | 310 | Sales promotion lines (billed at Rs 0-3: stock out, not sold; `is_promotion`, `promotion_units`); 184 B2B party master customers; 22 gift boxes = PACKAGING |
| 2.24 | 320 | Blinkit / Instamart portal downloads, converted to the existing sell-out and inventory layouts; 14 Blinkit feeders, 3 Instamart facilities, Punjab; platform stock kept out of our stock, in `mart.v_platform_stock_latest` |
| 2.25 | 330 | Owner's product range master (`PRODUCT_RANGE`): Keep = CONTINUED, Remove or not listed = DISCONTINUED |
| 2.26 | 340 | Amazon Selling Partner API: `AMAZON_FBA_INVENTORY`, `AMAZON_FBA_LEDGER`; API returns into the existing returns sources; Amazon's FBA count shown beside the ERP's (`v_amazon_fba_inventory_latest`, `v_amazon_fba_stock_check`), never added |
| 2.27 | 350 | Location type SUB_BRAND (DFAL, D-073): sellable, kept out of Ellementry stock, own view `mart.v_sub_brand_stock_latest` |
| 2.28 | 360 | Every GRN is a goods receipt (owner, D-089; 86 GRNs, 6,041 units were RETURN_INWARD); B2B client sheet categories as `partner_group` |
| 2.29 | 370 | Franchise stores' own Expand (server10): `FRANCHISE_RETAIL_SALES` (sell-out), `FRANCHISE_RETAIL_RETURN`, `FRANCHISE_INVENTORY_SNAPSHOT`; `mart.v_franchise_stock_check` |
| 2.30 | 380 | Franchise stock = the stores' own count in the franchise ERP (owner, D-080; system of record FRANCHISE_ERP on `CONSIGN_FR_*`); FR006 SCW and FR011 RK Puram closed RLS stores; `stock_category` on the stock views |
| 2.31 | 995 | Roles, grants and REVOKEs from PUBLIC in code; every warehouse object owned by `dw_owner` (S7; live 3 Dec 2026 00:03) |
| 2.32 | 390 | `mart.v_stock_by_date`: stock on every recorded stock day by stock group (owner, 3 Dec 2026); the Stock dashboard's stock-date and stock-group filters |

## Stock views (2.24-2.32)
- **Stock value = the warehouse only** (owner, 2 Dec 2026). Other stock is shown under its own stock group (`mart.stock_category`: Warehouse, Own stores, Amazon FBA, Quick commerce, Franchise stores, Shoppers Stop (shop-in-shop), Other).
- **Kept out of our own stock:** platform stock at Blinkit / Instamart facilities (2.24, `mart.v_platform_stock_latest`), sub-brand DFAL stock (2.27, `mart.v_sub_brand_stock_latest`) and Amazon's own FBA count (2.26, shown beside the ERP's).
- **Franchise stock** comes from the franchise stores' own ERP (2.29, 2.30): `v_stock_position_latest` takes `CONSIGN_FR_*` from the newest franchise snapshot; `v_stock_position_daily` leaves them out; `v_franchise_stock_check` shows the rebuilt ledger balance beside the stores' count.
- **`mart.v_stock_by_date` (2.32)**: every recorded stock day (month-ends since 31 Mar 2025, daily snapshots since 25 Nov 2026), with `stock_group`, `basis` and `is_latest` (each source's newest day). Blinkit and Instamart come from the platforms' own reports as their own groups, never in our stock value; Shoppers Stop is our movements with no opening balance. The view is in `warehouse/transform/sql/70_marts.sql`; `sql/390_stock_by_date.sql` only records the version.
- **Stock dashboard (2.32):** `analytics/scripts/stock_by_date.py` imports the view as dataset `stock_by_date` and edits the Stock dashboard in place: filters Stock date, Stock group and Category; tiles show each source's newest day until a stock date is picked, and the Warehouse group until a stock group is picked.

## Daily Expand export (schema 2.20, 25-26 Nov 2026)
The Windows task "Expand daily export" (07:07, `expand-data-sync/local/run_daily.ps1`) downloads 11 reports a day (12 on Mondays), files
them with `loader.inbox_sync`, backs up, loads, rebuilds and reconciles. `prototype_period_end` is `yesterday`, so every dashboard runs
to the day before the build; stock snapshots dated the morning after are kept (they are that day's closing stock).
- Loaded and used: Inventory Position, Retail / Domestic Sales and Returns, Pending PO (`ERP_PENDING_PO`: no Document Remark in
  Expand's layout, so the type comes from earlier exports of the PO, else the supplier's POs, else PURCHASE), Stock Listing (company-wide,
  not per location), Goods InTransit (destination from Issue to Channel).
- Loaded raw, not used yet: Purchase GRN (278), Issue to Channel (220), Receipt from Channel (402), Product Master List (18).
  Issue to Channel equals the old stock-transfer OUT file exactly (622 of 622 documents, 3,706 of 3,706 lines, 1 Apr - 15 Sep 2026).
  Receipt from Channel repeats each line once per scan; the largest NETQTY per document x SKU matches the old transfer IN file on
  3,032 of 3,034 lines. **Since 26 Nov 2026 they feed the stock ledger** (`stg.transfer_out` / `stg.transfer_in`, no schema
  change): a document in an old transfer file is taken from that file, any other comes from Issue (per document x SKU, the
  receiving name is ISSUETOCHANNEL without its ' (code)') or Receipt (largest NETQTY per document x SKU, sender
  RECEIPTFROMCHANNEL without its code). The fact keeps the transfer source names (check constraint); `batch_id` shows the report.
  New mapping: 'Dileep Essentials Pvt Ltd Mansarovar' and prefix JPR4/DC = STORE_JPR_MANSAROVAR. Effect: +3,168 transfer lines;
  stores after 15 Sep almost balance. Bagru's remaining gap is documents no export carries (inventory transfer, scrap,
  subcontractor, stock adjustments: D-124), not missing transfers.
- Product Master List has one row per SKU and price version (152,515 rows, 5,925 SKUs); which row is current is not known (the
  hand-made 13 Oct file matches no simple rule), so product attributes still come from the 13 Oct `ERP_ITEM_MASTER` file.

## Business rules that matter for every number
- **Money excludes GST** (BR-001/002/003). **Net sales = invoices − returns** (BR-004).
- **Quick-commerce sell-out is demand, never revenue** (BR-024).
- **Stock is valued at cost** (ERP item master COST). Where MRPs disagree, the higher one is current. Category comes from the ERP item master, else "Uncategorised".
- **Goods receipts arrive at Bagru** (BR-032). **PO remark Purchase / Return is confirmed** (BR-031).
- **Instamart (BR-034):** Cloudstore Retail, Cloudkart Ventures, Jupiter Kart (Kerala and Tamil Nadu), PJTJ Technologies and Moksh Enterprises are QUICK_COMMERCE_PARTNER accounts. Their stock is pooled at `CONSIGN_INSTAMART`.
- **Franchise and SIS (BR-035):** from the business's store status sheet (`exports/_originals/business_2026-11-02/`). 12 franchise accounts (RLS Enterprise ×5, Design Estate, Home Secrets, Shree Nirmal, Adya, Morghade, B Earth, Glimpsess; 6 running) each have a stock location `CONSIGN_FR_*`; Shoppers Stop Limited bills its 14 counters (8 running) on one account, pooled at `CONSIGN_SIS_SHOPPERS_STOP`. Own stores (COCO): C-Scheme, HYD Banjara Hills and Mansarovar (new, first bill 11 Oct 2026) running; Jaipur Meeraki (= "Jaipur Store") and CG Road closed.
- **Ellementry International = B2C export;** B2B export goes through Dileep.
- **Partner/employee stock is ledger-based, with no opening balance** (G-028), so it stays off the stock tiles. Exception since 2.30: franchise stock is the stores' own count in the franchise ERP (D-080).
- **Stock value = the warehouse only** (owner, 2 Dec 2026); other stock is shown under its own stock group. Platform stock (Blinkit / Instamart, 2.24) and sub-brand DFAL stock (2.27) are never in our stock value.
- **Gaps are shown as "no data", never 0.** Products with no MRP or cost are counted on their own tiles, never valued at 0.
- **Hand-made COO reports used `PRODASSESSABLEVALUE`, which includes GST,** so dashboard sales will be lower than those decks. Explain this once to management.

## Workspace 34 "Ellementry (live warehouse)" in the app

**Connector.** id 1 "ellementry_dw (mart, read-only)". Host `localhost:5432` (on the old laptop with Docker: `host.docker.internal`), user `ellementry_metrics`, schema `mart`. Every dataset is synced hourly. Physical schema `ws_8304153982f4` in the app database `ellementry_analytics` (local PostgreSQL 18 on this laptop, since 18 Nov 2026).

**Datasets (32):**
| id | dataset | mart view | rows | date column |
|---|---|---|---|---|
| 53 | net_sales_daily | v_net_sales_daily | 102,937 | calendar_date |
| 72 | sales_orders_daily | v_sales_orders_daily | 9,501 | calendar_date |
| 59 | returns_daily | v_returns_daily | 16,245 | calendar_date |
| 76 | returns_to_sale | v_return_to_sale | 18,788 | return_date |
| 81 | return_reasons | v_return_reasons (Amazon FBA and, from 2.17, Amazon self-shipped) | 5,376 | return_date |
| 54 | stock_position_latest | v_stock_position_latest | 4,974 | as_of_date |
| 75 | stock_position_daily | v_stock_position_daily (19 stock days) | 95,786 | snapshot_date |
| 78 | stock_movement_check | v_stock_movement_check | 98,863 | month_start_date |
| 58 | days_of_cover | v_days_of_cover | 4,836 | as_of_date |
| 79 | slow_stock | v_slow_stock | 4,731 | as_of_date |
| 80 | partner_stock_monthly | v_partner_stock_monthly | 36 | month_start_date |
| 55 | transfer_in_transit | v_transfer_in_transit | 1,484 | sent_date |
| 56 | open_purchase_orders | v_open_purchase_orders | 625 | po_date |
| 77 | purchase_order_lines | v_purchase_order_lines | 5,895 | po_date |
| 57 | supplier_lead_time | v_supplier_lead_time (from the GRN register) | 2,988 | po_date |
| 73 | fulfilment | v_fulfilment | 45,246 | order_date |
| 74 | quick_commerce_sell_out_daily | v_partner_sellout_daily | 6,003 | calendar_date |
| 82–84 | agent_alerts, agent_rules, agent_runs | v_agent_alerts, v_agent_rules, v_agent_runs (Phase 7) | 298 open alerts (2026-11-10) | raised_date |
| 60–62, 66–71 | partner_review, data_coverage, data_quality_latest, sources, load_batches, transform_runs, business_rules (35), data_gaps (28), source_notes | portal / data-health views | | |
| 63, 64, 65 | products (4,512), locations (90, incl. 13 franchise / SIS partner stock locations), channels (23) | lookup dimensions | | |

**Relationships (18).** Fact datasets join to products by `sku_code`, to locations by `location_code` and to channels by `channel_code`.

**Metrics (45):**
- **Sales:** net_sales, gross_sales, invoiced_sales, units_sold, bills, orders, average_bill, retail_net_sales, retail_bills, retail_average_bill, b2b_net_sales, sales_return_rate (lower is better).
- **Returns:** returns_value, units_returned, avg_days_to_return, amazon_units_returned.
- **Stock:** stock_on_hand, sellable_stock, **stock_value_cost** (headline), stock_value_mrp (reference only), stock_value_cost_history, cover_stock_value_cost, slow_stock_value_cost, stock_units_no_mrp, stock_units_no_cost, unexplained_stock_qty.
- **Supply:** open_po_qty, over_received_qty, units_in_transit, avg_lead_time_days.
- **Fulfilment:** deliveries, rto_rate (tracked channels only), late_shipment_rate, avg_order_to_ship_hours, avg_ship_to_deliver_days (tracked channels only).
- **Quick commerce / partners:** qc_units_sold, qc_sell_out_value, partner_stock_balance, partner_units_sent, partner_units_sold, partner_units_returned.
- **Data health:** dq_blocking_errors, dq_failed_checks, open_data_gaps, files_loaded.

**Calculated label columns** (made by `configure_warehouse_workspace.py`; the dashboards expect them): `sales_segment` (with "B2C export" for EXPORT_B2C and "B2B & partners (classification pending)" instead of Unknown), `channel` ("Classification pending"), `stock_position_latest.location_group`, `returns_to_sale.return_window`, `transfer_in_transit.route`.

## Dashboards (10, built by `scripts/build_executive_dashboards.py`)
Current ids are 192–201 (Stock 195, Fulfilment 196); they change on every rebuild because dashboards with the same names are replaced. The script runs every widget and reports any that come back empty.

| Dashboard | Main datasets | Notes |
|---|---|---|
| Executive overview | net_sales_daily, sales_orders_daily, stock_position_latest, fulfilment | FY 26-27 to 15 Sep vs the same period last year; stock at cost |
| Sales & channels | net_sales_daily, sales_orders_daily | |
| Returns | returns_daily, returns_to_sale, return_reasons | Amazon FBA reasons and "not delivered" |
| Stock | stock_position_latest, stock_position_daily, stock_movement_check; since 2.32 (3 Dec 2026) the stock widgets read stock_by_date | Snapshot 15 Sep 2026 at cost, month-end history, unexplained-stock check. Since 2.32: filters Stock date, Stock group, Category (`scripts/stock_by_date.py`) |
| Fulfilment | fulfilment | RTO and delivery time on tracked channels only |
| Purchasing & transfers | open_purchase_orders, purchase_order_lines, supplier_lead_time, transfer_in_transit | Unreceived transfers to own locations vs to FBA |
| Discontinued & slow stock | slow_stock | Days since the SKU last sold anywhere |
| Days of cover | days_of_cover | Cover bands, at cost |
| Instamart | partner_stock_monthly, quick_commerce_sell_out_daily, net_sales_daily | Sell-out, invoiced and rebuilt stock |
| Data health | data_quality_latest, data_gaps, load_batches | |

Choices that keep tiles honest:
- Periods are explicit dates, because the data ends on 15 Sep 2026.
- Stock tiles exclude partner ledger balances (no opening balance). The former "Blinkit" consignment balance (−5,749 units) was Zepto's (Kiranakart) returns of older supplies; since 2.21 it sits on CONSIGN_ZEPTO (inactive) and CONSIGN_BLINKIT holds Blink Commerce's stock. Since 2.32 the Stock dashboard reads `stock_by_date` and its tiles follow the Stock group filter (Warehouse by default); see "Stock views (2.24-2.32)".
- "In transit" counts transfers sent in the last 60 days; older unreceived transfers are a separate exception tile.

### COO readiness review (2026-11-03, live data, schema 2.15)
Every widget was run through the API (`POST /api/workspaces/34/dashboards/{id}/widgets/{wid}/data`) and the numbers checked.
The user chose **not to fix yet** ("Not now"); the fixes below are the next job when asked.

| Dashboard | Verdict | Why |
|---|---|---|
| Fulfilment | **Ready (reworked 2026-11-03)** | 45,246 orders, 37,243 delivered, RTO 7.8% (website; COD 16.2% vs prepaid 1.2%), late 10.7%, ~25 h order-to-ship, 4.8 days delivery |
| Discontinued & slow stock | Show | ₹3.86 Cr at cost (matches Stock); ₹53 L not sold 180+ days; partners excluded |
| Stock | **Ready (reworked 2026-11-03)**; caveats in its description | Month-end line: Bagru falls ~₹1 Cr in May 2025 (71,449 → 55,185 units; the stock check shows 16,677 units left with no document, part of D-124, not yet explained). "Sellable units" = "Units on hand" (the ERP report has no damaged split) |
| Instamart | Show, with caveats | Stock with Instamart (3,229) is rebuilt, no opening balance; city chart lists "Bangalore" and "bangalore" separately (city case not normalised) |
| Purchasing & transfers | Show, with caveats | FY 25-26 PO export date assumed, so overdue days are a minimum; very old open lines may just be unclosed in the ERP |
| Executive overview, Sales & channels | **Fix first** | Totals right, segment labels wrong (see fix 1) |
| Days of cover | **Fix first** | Includes partner ledger balances (see fix 2): headline ₹5.41 Cr, real ~₹3.80 Cr |
| Returns | **Fix first** | See fix 3 |
| Data health | Team only | Not for management |

**Stock and Fulfilment rework (2026-11-03, for the COO).** The user chose to show these two. Verified through the widget API and in the browser: every widget returns data; Location / Category (Stock) and Order date / Channel (Fulfilment) filters, Compare (last year), drill-down (location group → location, category → sub-category → product, month → day, status → channel) and Excel export all work.
- **App (frontend):** the dashboard description is shown under the title (screen and PDF), so caveats travel with the numbers; the Compare control is hidden on dashboards without a date filter.
- **Calculated columns** (now made by step 5 of `configure_warehouse_workspace.py`, not by hand): `fulfilment.order_status` (readable WMS status) and `stock_position_latest.location` (name, with "(closed)" for inactive locations).
- **Fulfilment:** six tiles (Orders, Delivered, RTO rate website, Shipped late, Order to ship hours, Delivery time days); orders by month and payment type; order status; monthly RTO and late-shipment trend; website RTO COD vs prepaid; channel and courier tables with plain column labels. The `deliveries` metric is `COUNT(*)` of WMS orders (cancelled and in transit included), so widgets call it "Orders".
- **Stock:** filters use the shared lookups `locations.location_name` and `products.category`, because a filter on a `stock_position_latest`-only field silently gives wrong numbers on the month-end (`stock_position_daily`) widget. Tiles: value, units, products in stock, continued, discontinued, units with no cost; new "Top 20 products by stock value" table; month-end line titled "at today's unit cost"; the description explains partner stock, closed stores, DFAL and the May 2025 Bagru drop.
- **Compare:** use "Last year" on ranges from 1 Apr 2026, or "Previous period" on ranges whose previous period is after 1 Apr 2025 (e.g. Aug vs Jul 2026). Earlier ones show "Not compared: data starts 1 Apr 2025". Red "!" pins on line charts are unusual-value markers (rolling-median z-score in `analytics.detect_anomalies`): Fulfilment flags late shipments in Apr 2025 (22.3%) and Oct 2025 (28.5%, the Diwali peak); Stock flags Apr 2025 and Mar 2026.
- Known data quirks the COO may see: category names from the ERP item master include "Gift Componenets" (typo) and both "Furniture" and "Furniture & Lighting"; "Shipped, no delivery update" (4,778) is mostly channels that send no delivery dates.

**Fixes (all in the app layer) - DONE 26 Nov 2026** (`configure_warehouse_workspace.py` SALES_SEGMENT and the 'Returned by' column; `build_executive_dashboards.py` NOT_PARTNER_COVER, RETAIL_RET / PARTNER_RET, the 8 biggest retail channels by units; every widget returns data):
1. **`sales_segment` calculated column** on `net_sales_daily` and `sales_orders_daily` (set in `scripts/configure_warehouse_workspace.py`, which patches it in place): `QUICK_COMMERCE_PARTNER` is labelled "Quick-commerce partner returns" but it is Instamart / Blinkit *net sales* (₹35.6 L in FY 26-27 to date); `FRANCHISE_PARTNER` and `SIS_PARTNER` (new in 2.15) fall into "B2B - other". Add "Quick commerce (sale-or-return)", "Franchise stores" and "Shoppers Stop (SIS)". The configure script only adds the B2C-export branch when missing, so the patch logic must also replace the old labels. Then rerun `build_executive_dashboards.py`.
2. **Days of cover:** `mart.v_days_of_cover` now has `PARTNER_CONSIGNMENT` rows (₹1.60 Cr: Shoppers Stop ₹38 L, RLS Gurugram ₹32 L, …), which are sent-minus-credit-notes balances, not stock (D-089, G-028). Add a `location_type neq PARTNER_CONSIGNMENT` filter to every Days of cover widget in `build_executive_dashboards.py` (like `OWN_STOCK` on Stock), or a calculated location group.
3. **Returns:** `returns_value` and `sales_return_rate` mix partner credit notes (franchise ₹74 L, Blinkit ₹53 L, unclassified ₹81 L) with customer returns, so the 11% headline is not a customer return rate; "Return rate by retail channel" shows Exports 98% and Flipkart 57% on tiny volumes (returns of sales before the period). Use a retail-only (`D2C_CHANNEL_ACCOUNT`) return rate for the headline, show partner returns separately, and drop or minimum-volume-filter the tiny channels.

## Still open (full list in `warehouse/docs/ISSUE_LOG.md`: 92 solved, 35 unsolved; review in `docs/WAREHOUSE_REVIEW_2026-11-12.md`)
- **Stock (15 open):**
  - Rest of the Bagru gap (D-124): scrap, stock adjustments, inventory transfers and subcontractor movements are not loaded by date and location. The ERP's detailed movement report fails ("Divide by zero"); the Summary could be run month by month. The Purchase Register needs the ERP login linked to a department.
  - Partner opening stock (D-080, G-028); Instamart opening stock and daily inventory (D-125, the business is on it). *3 Dec 2026: D-080 solved for franchise stores (their own ERP count, 2.30); Blinkit / Instamart stock comes from the portal downloads since 2.24.*
  - Transfer locations only in the document prefix (D-038); daily stock saving from now on (D-004).
  - Decisions: negative ERP stock (D-118, the business is on it), Amazon FBA inventory report (D-052), what DFAL is (D-073). *3 Dec 2026: D-073 answered (DFAL = sub-brand, kept apart, 2.27); Amazon's FBA inventory comes through the API since 2.26.*
  - Confirmations of evidence-based location mappings: D-071 (partly answered by the store sheet), D-072, D-075 (Lucknow only), D-127; as-of dates D-103, D-106.
- **Partner list (D-019):** franchise, SIS and Instamart accounts are classified, and since 12 Nov 2026 Titan, Culver Max, Expo Digital and Natures Basket are B2B customers (owner). ₹2.17 Cr (3,381 lines) is still unclassified, top names Blink Commerce (Blinkit, parked), Sundry Customer, The Home Story, Madhur Mangal. About 210 names have one to three bills and no returns (₹0.88 Cr). Needed: the owner's yes to classify those as outright B2B, then switch on `partner_list_complete`. The factory list (G-005) is also still needed.
- **Partner returns on two routes (D-089):** Shoppers Stop and closed franchises send goods back on credit notes (GIR) and on return POs (GRN). Both add stock at Bagru; only credit notes reduce the partner's stock. Partner balances (sent minus credit notes, no opening, no sell-out) are therefore not real stock and stay off the tiles.
- **Fulfilment:** the WMS dispatch report is the OMS report. Missing delivery dates and marketplace RTO must come from seller-panel or courier exports (D-112, D-113); courier codes need confirming (D-111).
- **Blinkit / Zepto (corrected 26 Nov 2026, schema 2.21):** KIRANAKART TECHNOLOGIES (4 branch names) is **Zepto** (arrangement ended; channel ZEPTO, CONSIGN_ZEPTO, inactive), not Blinkit. **Blinkit** buys only as **Blink Commerce Pvt. Ltd.**, sale-or-return (channel BLINKIT, CONSIGN_BLINKIT); the Blinkit sell-out file is linked to it. Blinkit's sell-out is not yet taken off CONSIGN_BLINKIT (Instamart's is, BR-034): owner to decide. The own Blinkit feeder locations (Mumbai M10, Pune P2) are unchanged.
- **Mappings added from data evidence are `is_confirmed = false`**, with the evidence in the notes, until the business confirms them.

## Limits the owner has accepted (12 Nov 2026)
- **Stock is month-end.** Daily stock uploads are not possible (G-001 closed, D-004 solved as an accepted limit). Stock dashboards and alerts read the latest month-end (or mid-month) report. *Superseded: the daily Expand export (2.20) saves a stock snapshot every day since 25 Nov 2026; `v_stock_by_date` (2.32) lists those days next to the month-ends.*
- **Instamart's past inventory cannot be fetched.** The dashboard shows a floor (`closing_qty_at_least`); one portal download on any single day, with sales loaded to that day, would give the true figure.
- **Blinkit** (Blink Commerce) is classified since 2.21 and counts in the reorder forecast like Instamart since 2.22 (owner, 27 Nov 2026); Zepto stays out.
- **"Discontinued" means "do not reorder, sell what is left"**; some discontinued products are no longer sold at all. The owner will say later how to split the two; until then stock-out and low-cover alerts cover continued products only.
- **Sales promotion (2.23, owner 27 Nov 2026):** trading items billed at Rs 0-3 are promotion (stock out, not sold, not in the reorder forecast); Sundry Customer's Rs 1 bills stay sales. The owner's B2B party master classifies 184 customers as B2B outright; 159 customers (Rs 1.15 Cr) are left for the owner in `reports/unclassified_customers_2026-11-27.xlsx`.
- **Not decided yet:** the rule for one-off B2B buyers (D-019), and the move from the fixed period (data ends 15 Sep 2026) to a monthly refresh.

## Agent runner (schema 2.16, Phase 7, 2026-11-10)
`warehouse/agents/` (`python dw.py agents run all`, after a successful build). Preconditions: the latest `meta.transform_run` SUCCEEDED and no failed ERROR check; every setting a rule names exists and is a number. Each agent (STOCK, OPERATIONS) writes one `insight.model_run` (parameters = the settings used, `data_as_of_date` = the build's period end) and its alerts in one transaction (FAILED and nothing else on any error). A rule whose process has no data for the latest month (`mart.v_data_coverage` = NONE) is skipped and named in the run notes.
- **STK-A01 stock-out with demand** (CRITICAL): continued trading products with units sold (external customers) or sent out by transfer in the 30 days to the period end at a sellable, non-partner location, and no sellable stock there (no snapshot row counts as 0). 131 on the 15 Sep build (91 at Amazon FBA, 18 at Bagru, 22 at own stores).
- **STK-A02 low cover** (WARNING): continued products with sellable stock whose `v_days_of_cover` is below `stock.low_cover_days` (7). Partner consignment (ledger-based) is left out. 19.
- **OPS-A02 purchase order overdue**: one alert per PO with lines of document remark PURCHASE (BR-031, confirmed), a due date, pending units and days past due; CRITICAL when the worst line is more than `ops.po_overdue_critical_days` (14) late. 148 (113 critical); many are months old (the most overdue, PO/150/25-26, 361 days), which suggests POs that were never closed in the ERP. PRD-001 FR-OPS-05 would hold these back until suppliers are classified (G-005); BR-031's Purchase remark is used instead.
- One open event per `identity_key` (rule + SKU + location, or rule + PO); a condition that still holds refreshes its event, one that no longer holds is RESOLVED by `stock_ai` / `operations_ai`; a rule switched off resolves its open events. Same build + same settings = same alerts.
- Not built yet (PRD-001, add one at a time with the owner): REORDER / TRANSFER / LIQUIDATE / EXPEDITE recommendations, STK-A03..A06, OPS-A01 transit, OPS-A03..A08, and the fulfilment rules (off until G-003).

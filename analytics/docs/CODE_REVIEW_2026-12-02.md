# Code review before the cloud move (2 Dec 2026)

This is pre-cloud checklist Phase 3. It covers every code area:
- `expand-data-sync` (reviewed directly, 7 issues, **all fixed**);
- the warehouse Python;
- the warehouse SQL;
- the app backend;
- the frontend and the admin scripts.

The last four were reviewed by 4 parallel read-only reviewers. Nothing was run against a database during the review.

**Status column:**
- **checked**: I confirmed it in the code or the data myself;
- **reported**: the reviewer read the code; I have not re-checked it;
- **no effect now**: checked against live data, and today's data does not trigger it.

## Batch A status (2 Dec 2026, evening): ALL 17 FIXED, not committed, not yet on live
- **Backend A1–A9:** `tests/test_review_2026_12_02.py` has 11 regression tests; all 11 failed on the old code. 290+ backend tests now pass.
  - A1 adds the setting `APP_TIMEZONE` (default Asia/Kolkata), plus `TZ` / `PGTZ` in docker-compose.
  - A2: "last N days" now covers exactly N days.
  - A3: time charts keep the newest rows and report truncated.
  - A4: comparison buckets are re-aligned to the bucket start.
  - A5: one query block per date column.
  - A6: NULLIF on every divisor of a composite metric.
  - A7: a per-schema advisory lock on loads.
  - A8: no borrowing of an unrelated dataset's column; a warning when the fact's own column is used.
  - A9: `cardinality` is re-checked after every load, with a double-counting warning.
- **SQL A10–A11:** tested on trial in a rolled-back transaction.
  - Orders/day: 307 promotion units are no longer counted as sold.
  - In transit: the 185 partly received lines (391 units) are now shown.
  - **Days of cover keeps promotion units on purpose:** it measures stock leaving the location, as transfers out do. Owner confirmed 2 Dec 2026: keep them.
- **Warehouse A12–A14:**
  - A shared load order (`loader/manifest_order.py`): checked against live batch order, and a rebuild gives the same result for all 33 sources.
  - Linux: PG_BIN found on PATH, case-insensitive globs, and an f-string that works on Python 3.10+.
  - 24 loader tests pass.
- **Frontend A15–A16:** the type check passes. **Script A17:** existing dashboards are replaced only with `--replace-existing`, never Stock or Fulfilment, and the new one is built first.
- **Also fixed:**
  - `tests/test_data_issues.py` and `evals/sets/issues.yaml` still referred to issues solved on 1–2 Dec (D-071, D-127, D-111, D-036, D-080/D-125). They now check only live issues.
  - Issue tests: 17 pass.

## Batch B status (2 Dec 2026, night): 15 FIXED, 3 NOT A BUG after checking; not committed, not on live
- **Backend B1–B3:** fixed, with 9 regression tests in `tests/test_review_b_2026_12_02.py` (8 of them failed on the old code). Related runs: 237 passed / 1 skipped, plus 70 passed.
  - B1: a user cannot build a query table on a dataset hidden from them, and a query table that reads a hidden dataset (directly or through another query table) is hidden too.
  - B2: hiding a column affects display and selection only; business rules, metric filters, metric dates and the default date still use it. A rule whose column is gone now gives a warning.
  - B3: the 2,000,000-row cap is kept, but it is now logged and shown in the sync, import and schedule results.
- **Warehouse B4–B8:** 34 tests pass.
  - B4: returns and inventory TSVs are read without quote handling. The FBA ledger really is quoted and keeps it. Real files read identically before and after.
  - B5: any failure stops only its own file, and the run exits 1. Converted xlsx files are now byte-identical on rerun, so they are no longer filed and loaded twice. The duplicate lines already in the manifest are left as they are.
  - B6: reconcile prints DIFF on a check with no rows instead of crashing.
  - B7: a different same-day file with the same name is kept as `<name>__<sha8>`.
  - **B8 not a bug:** GRN numbers carry the financial year (`.../25-26`); 1,792 of 1,792 headers match.
- **SQL B9–B13:** tested on trial in rolled-back transactions.
  - **B9 not a bug, and the suggested fix would be wrong:** the only locations missing from the newest stock file are 3 closed stores (DEPL Lucknow, FBA DED5, Ahmedabad CG Road, with 1,158 units in their last files). Taking the newest file per location would bring that stock back.
  - B10: a new column `customer_returned_qty` (215 franchise customer-return units), so sent − returned − sold + customer returns = net in all 336 rows. Every partner movement has a cost, so the value part has no effect now.
  - B11: a missing setting row now excludes nothing, instead of showing every product with no sales. The numbers today are unchanged (14,404 rows).
  - **B12 not a bug:** 0 of 3,786 return lines are lost. The monthly files are cut at India midnight.
  - B13: product history is now dated by the newest product file of any kind (30 Nov), not the September master. Nothing on screen uses it.
- **Frontend B14–B17:** type check passes. B14: positions are saved only by the layout call, and pending moves are saved before a reload. B15: the "worth a look" question is asked once, and each dashboard gets a fresh assistant. B16: stale conversation responses are ignored. B17: a download after sign-out goes to sign-in, and errors are shown.
- **Scripts B18:** shared sign-in token; dashboards found by key; every response checked; load_test cleans up its temporary members on failure. Compiled only, not run.
- **Left open (minor, noted by the fixers):**
  - the same out-of-order race inside the assistant panel's thread switch;
  - `inbox_sync.collect_one` silently skips a different file with an already-collected name;
  - reconcile crashes if a source has no files at all;
  - `load_test.py` samples the database through docker exec, which this laptop does not have.

## Batch C status (2 Dec 2026, night): ALL FIXED, including the 4 Batch B leftovers; not committed, not on live
- **SQL** (tested on trial, rolled back):
  - `stock_category` puts FRANCHISE_STORE under 'Franchise stores'; the category totals are unchanged.
  - In the ledger, the employee and sale-or-return rules now come before the promotion rule (0 such lines today).
  - The 380 comment now says that v_stock_position_daily leaves franchise locations out.
- **Warehouse** (`tests/test_review_batch_c.py`, 26 tests; 100 passed and 13 skipped together with the related files):
  - `dw.py` flags are handled properly. The daily job's `backup <file>`, `transform run` and `agents run all` give the same commands as before.
  - `load.py` keeps the real rejection error.
  - Reconcile handles blank keys as staging does. Dispatch now keeps every row of the latest file, matching staging.
  - Portal default dates use India time.
  - Reconcile with no files for a source prints DIFF.
  - `inbox_sync.collect_one` keeps a different same-name file as `__<sha8>`.
- **App** (`tests/test_review_c_2026_12_02.py`, 9 tests; 218 related tests pass; type check passes):
  - `/sql` puts its 5,000-row cap into the SQL itself.
  - Exports are capped at `EXPORT_ROW_LIMIT` = 500,000 with an `X-Truncated` header and a message on screen.
  - Integer type inference uses every value, and integer columns stay `Int64`.
  - The chart type resets per thread.
  - The assistant panel ignores stale thread responses.
  - `load_test.py` samples the database directly (docker exec only with `LOADTEST_DOCKER_DB`).
- **For the server move (not changed):** `expand-data-sync/sync/portals.py:533` and `amazon.py:152,174` use the computer's date. That is fine for the 07:07 IST run even on a UTC server (01:37 UTC is the same day). Set the server's timezone to IST, or pass `--today`, if a run is ever scheduled between 00:00 and 05:30 IST.

## Batch A: wrong numbers on screen, or blocks the server move (fix first)
| # | Where | Issue | Status |
|---|---|---|---|
| A1 | backend `config.py:122` `today()` | Uses the computer's date. The Linux server runs in UTC, so between 00:00 and 05:30 IST, "today", "this month" and "FY to date" fall one day early. Timestamps can also shift 5.5 h. Set the IST timezone explicitly. | checked |
| A2 | backend `services/filters.py:124` | `{"last": 7, "unit": "days"}` covers 8 days. The assistant's "last 7 days" therefore differs from the dashboard's "Last 7 days". | checked |
| A3 | backend `query_engine.py` default LIMIT 1000 | Long daily charts silently lose their newest rows (sorted oldest first, then cut at 1,000), and nothing says "truncated". | reported |
| A4 | backend `analytics.py` compare | "Previous year / previous period" never matches weekly buckets (and month buckets for FY to date), so the change % is blank. | reported |
| A5 | backend `query_engine.py:380` | Two metrics on one dataset with different date columns are both filtered on the first one's date. | reported |
| A6 | backend composite metrics | No guard against division by zero: a store with net sales of exactly 0 makes the whole widget fail. | reported |
| A7 | backend syncs | Two syncs at the same time collide. This is the "tuple concurrently updated" error we have seen. A lock is needed. | reported (matches what we saw) |
| A8 | backend `query_engine.py:219` | If a field's dataset cannot be reached, it falls back to any same-named column, so a chart can be labelled "store name" while showing product names. | reported |
| A9 | backend relationships | Lookup uniqueness is checked only when the link is created. A later duplicate SKU in the product master doubles that SKU's sales with no warning. | reported |
| A10 | SQL `70_marts.sql:357, 273, 526` | Promotion (₹0–3) units count as sold in orders-per-day, days of cover and slow stock, but not in net sales. 274 lines / 308 units so far. | reported |
| A11 | SQL `70_marts.sql:211` | A partly received transfer drops out of "in transit" entirely: 60 of 100 received means the missing 40 are never flagged. | reported |
| A12 | warehouse `load_manifest.py:126` | A full rebuild loads files in name order, not download order, so an older file can win over a newer one. Reconcile uses yet another order. | reported |
| A13 | warehouse `inbox_sync.py:74` | Needs Python 3.12 or later. The laptop has 3.12.10, so it is fine here; the server must get Python 3.12. | checked (laptop OK) |
| A14 | warehouse globs (`*.tsv`, `*.xlsx`, `*.csv`) and `dw.py` PG_BIN | Linux is case-sensitive and has no `C:\Program Files`. | checked (PG_BIN) |
| A15 | frontend `ReorderSkuPage.tsx:441` | On the reorder chart, the hover date shows one day early for viewers in India. | checked |
| A16 | frontend `lib/format.ts:12` | ₹99,99,800 shows as "₹100.00 L" instead of "₹1.00 Cr". | checked |
| A17 | scripts `build_executive_dashboards.py:438` | Deletes the live dashboard first and then creates the new one. If that fails, the dashboard is gone, with its links and saved filters. Must never be run on live, as already noted. | checked |

## Batch B: data safety and robustness
| # | Where | Issue | Status |
|---|---|---|---|
| B1 | backend `datasets.py:357` | Query tables get around "hidden dataset" access rules, so a hidden dataset can be read through one. **Security.** | reported |
| B2 | backend hidden columns | Hiding a column silently switches off business rules that use it. | reported |
| B3 | backend connectors | Tables are cut at 2,000,000 rows with no warning. Today's largest is 135k rows. | no effect now |
| B4 | warehouse `normalise_amazon_*.py` | Tab-separated files are parsed with quote handling, so a product name that starts with `"` breaks the day's file. | reported |
| B5 | warehouse `normalise_qc_portals.py` | One bad portal file stops the conversion of all the others. Same-day reruns add duplicate load batches (the numbers are unaffected). | reported |
| B6 | warehouse `reconcile.py:196` | A check with no rows crashes reconcile instead of printing DIFF. | reported |
| B7 | warehouse `inbox_sync.py:397` | Two different same-day downloads with the same name overwrite the "as received" copy. | reported |
| B8 | warehouse `normalise_grn_register.py:79` | Repeated GRN lines are merged on the GRN number alone. That is safe only if GRN numbers don't restart in April. | reported (to check like returns) |
| B9 | SQL `70_marts.sql:71` | The latest stock snapshot is taken per source, not per location, so a store missing from the newest franchise file disappears. | reported |
| B10 | SQL `v_partner_stock_monthly` | Franchise customer returns are missing from sent − returned − sold, and items without a cost are silently left out of the value. | reported |
| B11 | SQL `v_reorder_sales_monthly` | If the excluded-channels setting row were missing, every product would read "no sales". The row exists today. | no effect now |
| B12 | SQL Amazon FBA returns | Returns from 00:00 to 05:30 IST can be dropped between daily files. | reported (low confidence) |
| B13 | SQL product history | A lifecycle change from the product range file is dated to the September master. | reported |
| B14 | frontend `DashboardView.tsx:354` | Renaming a tile right after dragging it moves the tile back. | checked |
| B15 | frontend assistant panel | Reopening the chat re-asks the last "worth a look" question (a paid AI call). Switching dashboards keeps the old conversation. | reported |
| B16 | frontend `AskPage.tsx` | Switching conversations quickly can show one conversation's answers under another. | reported |
| B17 | frontend downloads | After the idle sign-out, Export and CSV do nothing, with no message. | reported |
| B18 | scripts `update_dashboard_widgets.py`, `stock_warehouse_only.py`, `load_test.py` | Stop half-way on an error; dashboards are found by name, not key; no sign-in token. | reported |

## Batch C: minor
- SQL `stock_category` would put FRANCHISE_STORE in "Other". The two such locations hold no stock, so there is **no effect now**.
- SQL: the promotion rule is checked before the employee and consignment rules. No ₹0–3 line has gone to employees or partners, so there is **no effect now**.
- SQL: 380 migration comment wording.
- `dw.py` argument handling with flags.
- `load.py`: the real error is replaced by "not registered".
- Reconcile blank keys.
- Portal file dates use the local date (the same issue as A1).
- `/sql` and export read whole tables with no row cap.
- Integer columns become float after row 2,000.
- Chat chart type kept between threads.

## Checked and not a problem
- **SQL 10_stg returns dedupe by number only:** in live data no retail return number or domestic credit-note number appears in more than one financial year (data from Apr 2025 to Dec 2026). The numbers do not restart, so nothing is lost.
- **Frontend XSS:** no `dangerouslySetInnerHTML`, and chart tooltips are escaped.
- **Migrations 300–380:** safe to re-run and to build on a fresh database.

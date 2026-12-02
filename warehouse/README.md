# Ellementry Data Warehouse — v2.23

Target: PostgreSQL 16+ (local; runs on the PostgreSQL 18 service on this PC), portable to a cloud warehouse later.
Status: v2.4 = v2.3 plus the supply / fulfilment / stock dashboard fixes (below). v2.3 = v2.2 (business-first model,
loaders, full transform) plus purchase-order document type, shipments from
the WMS dispatch export, platform sell-out from the monthly Blinkit / Instamart workbooks, and mart views for executive
dashboards. Loaded and reconciled on the full 1.5-year exports (Apr 2025 - Sep 2026). It feeds Ellementry Analytics
(`../ellementry`), which reads the `mart` views through the read-only `ellementry_metrics` role.

## Day-to-day commands (Windows, from this folder)

The admin login lives in `.env` (git-ignored) as `ADMIN_DATABASE_URL`; `dw.py` reads it and never prints it.
`DW_DATABASE=<name>` points any command at another database (e.g. a trial copy).

```bash
python dw.py backup                                   # pg_dump to ../backups (in the project folder), verified
python load_manifest.py ../exports                    # load every new file listed in ../exports/MANIFEST.tsv
python dw.py transform run                            # rebuild stg -> core -> marts (all or nothing)
python reconcile.py ../exports                        # totals from the files vs the warehouse
python -m loader.normalise_platform_sales <workbook> BLINKIT_SALES|INSTAMART_SALES ../exports/sellout --log ../exports/sellout/NORMALISE_LOG.tsv
python -m loader.normalise_amazon_seller_returns <folder of .tsv reports> ../exports/returns/AMAZON_SELLER_RETURNS__<from>_<to>.csv --log ../exports/returns/NORMALISE_LOG.tsv
python -m loader.normalise_doc_stock_movement <DocumentWiseStockMovement.xls> ../exports/state/ERP_DOC_STOCK_MOVEMENT__<from>_<to>.csv --log ../exports/state/NORMALISE_LOG.tsv
DW_DATABASE=dw_test python dw.py pytest -q            # tests, never against ellementry_dw
```

Exports live in `../exports` (outside git: they hold customer data), one canonical copy per source and period,
listed in `MANIFEST.tsv` with sha256, rows, period and as-of date. A new export: copy it there, add its manifest line,
then `load_manifest.py` (already loaded files are skipped by the loader), `transform run`, `reconcile.py`.

Mart views added in 2.3 for dashboards: `v_sales_orders_daily` (bills, orders, average bill), `v_fulfilment`
(order-to-ship, delivery, SLA, RTO), `v_partner_sellout_daily` (quick-commerce demand, never revenue),
`v_stock_position_daily` (every saved stock day), `v_return_to_sale` (days from sale to return).

2.4 (`sql/120_supply_dashboard_fixes.sql`), all additive:
- **ERP item master** (`ERP_ITEM_MASTER`, the "Product Master List" export) is a source. It only fills product
  attributes no better source holds: it gave a category to 2,218 products that had none, and an MRP to 2 trading SKUs.
- **`v_stock_position_latest`** gains `category_label` (never blank), `mrp_status` and `stock_value_mrp`
  (NULL, not 0, when no source holds an MRP).
- **`v_days_of_cover`** counts transfers out as well as sales, so Bagru's cover is no longer overstated.
- **`v_fulfilment`** gains `courier_group` (ref.code_mapping COURIER: 39 WMS spellings, about 10 companies),
  `is_delivery_tracked` and `is_rto_tracked` (per channel, from the data), and drops weights over 100 kg.
- **`v_transfer_in_transit`** gains `destination_group` (Amazon FBA vs own locations), `transit_status` and `receipt_note`.
- **`v_open_purchase_orders`** gains `as_of_is_assumed`, `has_due_date`, `due_status`. New **`v_purchase_order_lines`**:
  every PO line with `is_open`, `is_over_received`, `over_received_qty`.
- **`meta.load_batch.as_of_is_assumed`**, set by `loader load --as-of-assumed` (load_manifest passes it when the
  manifest note says the as-of date is assumed).
- New WARN checks: `courier_unmapped`, `shipment_weight_suspect`.

2.5 (`sql/130_shipment_sales_link.sql`): WMS shipments are linked to ERP bills by Invoice No, else **Extern Order No**
(= the bill's ORDER_NUMBER / DOCREFNUM, the marketplace order ID), else Tracking No = the bill's AWB. The WMS Invoice
No of marketplace orders (`M26-…`, `M44-…`) is the marketplace's own invoice, so on its own it linked only 55% of
deliveries. `fact_shipment.sales_bill_number` / `sales_link_method` record the link; multi-SKU quantities are taken
from all bills of the order.

2.6 (`sql/140_bill_financial_year.sql`): a sales bill is its number **within a financial year**. The ERP restarts
bill series every April, and staging used to keep only the newest file's bill per number, which silently dropped
2,086 FY 25-26 retail lines (₹26.1 lakh excl. GST, Apr-Jul 2025). `fact_sales_line.bill_fy_start` is now part of
the line's identity; returns link to the latest bill of that number dated on or before the return; `reconcile.py`
uses the same key (it had the same blind spot, so its earlier 28/28 missed this).

2.7 (`sql/150_shipment_sku_quantity_rules.sql`): two exact rules for multi-SKU dispatch rows that no bill explains:
ONE_EACH (row quantity = number of SKUs, so 1 each) and REMAINDER (the one unknown SKU gets the row quantity minus the
others). Unallocated SKU lines: 2,799 (2.4) -> 338 (2.5) -> 31 (2.6) -> 4, which are genuinely unknowable (2 SKUs, 3 units).

2.8 (`sql/160_cost_and_category.sql`), business rules given on 2026-10-27:
- **Stock is valued at cost**: `dim_product.current_cost` = the ERP item master COST; `v_stock_position_latest` gains
  `unit_cost`, `stock_value_cost`, `cost_status`, `sub_category_label` (`v_stock_position_daily`: `unit_cost`,
  `stock_value_cost`). Every trading SKU in stock has a cost: ₹3.86 Cr at cost on 15 Sep 2026 (₹14.80 Cr at MRP).
- **Where MRPs disagree, the higher one is current** (prices were raised; the lower MRP is old stock): the current MRP
  is the highest of the stock report, the latest invoice and the item master.
- **Category and sub-category come from the ERP item master only**; no category there = uncategorised. The item master
  CATEGORY is the top level (Decor, Tableware...), SUBCATEGORY the finer one the stock report used.
- **Ellementry International = B2C export** (channel `EXPORT_B2C`, confirmed); B2B exports go through Dileep.

2.9 (`sql/170_goods_receipt_location.sql`): **goods receipts arrive at Bagru** (rule BR-032, business confirmed;
gap G-025 closed). Setting `goods_receipt_location` = BAGRU_WH places all 4,906 receipts. They enter the stock ledger
once purchase vs return-inward is known: rule BR-031 confirmed, or the factory list (G-005).

2.10 (`sql/180_po_remark_confirmed.sql`): **rule BR-031 confirmed** (switch `po_document_remark_confirmed` = true).
Return-inward lines leave open POs (682 -> 625 lines) and lead time (purchase lines only: 2,054, avg 75 days); all
4,906 receipts enter the stock ledger (2,054 GOODS_RECEIPT, 3,33,147 units; 2,852 RETURN_INWARD, 5,972 units).
This surfaced a gap: `implied_negative_opening_stock` 23 -> 296, of which 284 SKUs at Bagru, ~20,700 units received
in the period whose way out is in no export (assemblies? consumption? another ERP location?). List:
`reports/bagru_unexplained_outflow.csv`; the month-end stock exports will narrow it down.

2.11 (`sql/190_stock_history.sql`, `transform/sql/45_stock_check.sql`): **stock history** from the month-end stock
reports (31 Mar 2025 - 31 Aug 2026, received Oct 2026; 19 stock days with 15 Sep 2026). The report of the day before
the period is kept as opening stock (BR-033). New `mart.v_stock_movement_check`: between two saved stock days, opening +
recorded movements vs closing, per location and SKU (`unexplained_qty`); check `stock_movement_unexplained` replaces
`implied_negative_opening_stock`. Findings: month-to-month swings at Bagru are mostly receipt timing (one date per PO line,
G-027); over the whole period Bagru has 55,188 units that left and 71,350 that arrived with no document in the exports
(purchases without a PO, sets assembled at Bagru, packaging used): `reports/bagru_unexplained_stock.csv`. The 2.10
"received with no way out" reading came from the missing opening stock and is superseded. The 7 locations named in
the report filter without a column never had a column in any of the 19 reports: they hold no stock.

2.12 (`sql/200_po_export_date.sql`): both Pending PO exports dated **26 Sep 2026** (file metadata; the FY 25-26 file
holds receipts to 24 Sep 2026), so open PO lines are no longer "export date assumed" (D-083 / D-094). Also fixed in the
normaliser (no schema change): the Instamart workbook's "june" sheet carries 37 July orders pasted one column to the
left; they are copies of rows on the "july" sheet and are dropped (July 2025: 59,550 -> 310 units; D-126).

Seeds and transform, 2 Nov 2026 (no schema change): **Instamart's buying accounts** (rule BR-034, business list):
Cloudstore Retail, Cloudkart Ventures, Jupiter Kart (Kerala, Tamil Nadu), PJTJ Technologies, Moksh Enterprises are
Instamart partners, sale-or-return, with stock pooled at the virtual location CONSIGN_INSTAMART; Instamart's sell-out
leaves it. Implied Instamart stock on 15 Sep 2026: about 3,229 units on top of an unknown opening stock (D-125).

2.13 (`sql/210_return_reasons.sql`): **Amazon FBA customer returns** as a source (`AMAZON_CUSTOMER_RETURNS`, CSV, date
format `iso_timestamp`): `core.fact_return_reason_line` and `mart.v_return_reasons` (reason, reason group, condition on
return; customer-comments stays in raw). Amazon listing suffixes (-FBA, -FBA1, __fba, -GBL, _New, -V) are stripped to our
SKU. New views for the dashboards built on 2 Nov: `mart.v_slow_stock` (days since the SKU last sold, by band),
`mart.v_partner_stock_monthly` (sent / returned / sold / balance at sale-or-return partners), and `v_days_of_cover`
gains `stock_value_cost`, `category_label`, `cover_band`. The Shopify returns export was not loaded: every reason in it
is "other-reason".

2.23 (`sql/310_promotion_and_b2b_partners.sql` + seeds, 27 Nov 2026): **sales promotion** (owner): trading items billed at
Rs 0-3 a unit (`promotion_max_unit_rate`) are flagged `core.fact_sales_line.is_promotion`; the stock leaves as movement
PROMOTION (type 19) but the units are left out of `v_net_sales_daily.units_sold` (new column `promotion_units`) and so out
of the reorder forecast; the rupees stay in net sales. Sundry Customer is excluded (`promotion_exclude_partners`: a real
customer billed at Rs 1 to hold stock). Seeds: 184 customers from the owner's B2B party master are `B2B_CUSTOMER`
(Sundry included); 22 corrugated gift boxes are PACKAGING (`ITEM_TYPE` overrides). Unclassified sales Rs 2.24 Cr -> 1.04 Cr.

2.22 (`sql/300_reorder_blinkit.sql`, 27 Nov 2026): Blinkit counts in the reorder sales like Instamart (owner); Zepto stays out.

2.21 (`sql/290_zepto_blinkit.sql` + seeds, 26 Nov 2026): KIRANAKART TECHNOLOGIES is **Zepto** (channel ZEPTO, CONSIGN_ZEPTO,
both inactive), not Blinkit; **Blink Commerce Pvt. Ltd.** is Blinkit's sale-or-return partner (CONSIGN_BLINKIT; the Blinkit
sell-out is linked to it). `reorder.excluded_channels` gains ZEPTO, so the reorder scope is unchanged.

2.20 (`sql/280_expand_daily_sources.sql`, 25-26 Nov 2026): the **daily Expand export** (`../expand-data-sync`) feeds the
warehouse every morning, and `prototype_period_end` = `yesterday` (resolved by `transform` when it runs; `reconcile.py` uses the
period the last build recorded; snapshots of the morning after the period end are kept). Seven new sources, all in Expand's own
layouts (contracts built with `python -m loader.build_contracts <samples> --only SOURCE ...`):
- used: `ERP_STOCK_LISTING` -> `core.fact_stock_status` / `mart.v_stock_status_latest` (company-wide; reorder blocked qty =
  unusable + allocated); `ERP_GOODS_IN_TRANSIT` -> `core.fact_goods_in_transit` / `mart.v_goods_in_transit` (destination from Issue
  to Channel); `ERP_PENDING_PO` read with the hand-edited `ERP_PURCHASE_ORDER` files into `stg.purchase_order` (no Document
  Remark: type from earlier exports of the PO, else the supplier's POs, else PURCHASE; column `document_type_basis`);
- raw only: `ERP_PURCHASE_GRN`, `ERP_ISSUE_TO_CHANNEL` (equals the old transfer OUT file exactly), `ERP_RECEIPT_FROM_CHANNEL`
  (one row per scan), `ERP_PRODUCT_MASTER_LIST` (one row per SKU and price version).

2.14 (`sql/220_grn_register.sql`): the **ERP goods-receipt register** (MRN Register, downloaded from the ERP on 2 Nov
2026) as a source, `ERP_GRN_REGISTER`. The report prints a GRN header row plus item rows and repeats item rows once per
debit-note memo; `python -m loader.normalise_grn_register` flattens it and keeps repeats once (its quantities equal the
ERP's own GRN movement for 1,694 of 1,698 products). `core.fact_grn_line` (own date per receipt, every GRN, including
60,318 units on closed POs missing from the Pending PO export) now feeds the stock ledger and `v_supplier_lead_time`;
the PO export's receipts are used only when no register is loaded. Purchase vs return-inward: the PO's remark, else
the supplier's POs, else purchase. Stock check after 2.14: arrived without a document 1,44,152 -> 54,541 units.

2.15 (`sql/230_store_status.sql` + seeds): the business's **store status sheet** (2 Nov 2026: every store with type COCO /
Franchise / SIS and Running / Closed). Its 12 franchise accounts and Shoppers Stop Limited (14 SIS counters on one billing
account) are sale-or-return partners in `ref.partner_list` (BR-035), each with a partner stock location
(`CONSIGN_FR_*`, `CONSIGN_SIS_SHOPPERS_STOP`; `operated_by` gains 'SIS'). Own stores' status from the sheet: C-Scheme,
HYD and Mansarovar (new, first bill 11 Oct 2026) running; Jaipur Meeraki ('Jaipur Store') and CG Road closed. Unclassified
domestic sales fell from about Rs 10.5 Cr to Rs 5.89 Cr; franchise net sales Rs 2.91 Cr, SIS Rs 0.84 Cr.

2.17 (`sql/250_review_sources.sql`, warehouse review of 12 Nov 2026): two exports that had been received but never loaded,
and three things read from data already in the warehouse.
- **Amazon seller-fulfilled returns** (`AMAZON_SELLER_RETURNS`: Seller Central "Manage Seller Fulfilled Returns" reports,
  joined by `python -m loader.normalise_amazon_seller_returns <folder> <out.csv>`): return reasons for the Amazon orders
  we ship ourselves, in the existing `core.fact_return_reason_line` (channel `AMAZON_SELF_SHIP`). Rejected and undelivered
  parcels all carry the reason `UND-UNKNOWN`, so the report's return type is appended (`UND-REJECTED`,
  `UND-UNDELIVERED`): 521 of 2,078 units were not delivered, the RTO the WMS never records for Amazon (D-112).
- **ERP Document Wise Stock Movement** (`ERP_DOC_STOCK_MOVEMENT`, flattened by
  `python -m loader.normalise_doc_stock_movement <report.xls> <out.csv>`; load with `--as-of` = the last day of its period):
  units per product and ERP document type for a whole period, all locations together, in `core.fact_erp_document_movement`.
  It has no dates or locations inside the period, so it never enters the stock ledger. `ref.code_mapping`
  `ERP_DOCUMENT_COVERAGE` says which document types no other export carries (scrap, stock increase / decrease, inventory
  transfer, sub-contractor DN / GIN, return to supplier). New view `mart.v_unexplained_stock_by_document`: per product over
  the whole period the net stock gap is 86,832 units, those documents account for 59,450, and 27,382 remain (D-124).
- **Partner stock floor**: `mart.v_partner_stock_monthly` gains `min_opening_qty` (how far each product's running balance
  falls below zero, added up: the least opening stock the partner must have held) and `closing_qty_at_least`. Instamart:
  at least 1,541 units on 1 Apr 2025, so at least 4,770 on 15 Sep 2026 (rebuilt balance 3,229). A floor, never a count.
- **Partner list** (owner, 12 Nov 2026): Titan Company (4 accounts), Culver Max Entertainment, Expo Digital India and
  Natures Basket are outright B2B customers. Unclassified domestic sales: Rs 5.89 Cr -> Rs 2.17 Cr.
- **Registers**: gaps G-001 (daily stock: accepted limit, stock is month-end), G-021 (cost) and G-027 (GRN register)
  closed; the check `po_lines_with_several_receipts` no longer warns once the GRN register is loaded. New checks:
  `return_reason_units_reconcile` and `erp_document_movement_reconcile` (ERROR), `return_reason_unmapped`,
  `return_reason_unknown_product`, `erp_document_type_unmapped` (WARN).

## Layout

```
build_db.sh                   builds everything in order, stops at first error
sql/000_schemas.sql           meta, ref, raw, stg, core, mart
sql/010_meta.sql              source registry, load audit, DQ results, settings
sql/015_meta_seed.sql         the 14 registered sources + cut-off settings
sql/020_ref.sql               mapping tables (locations, channels, partners, codes)
sql/030_core_dimensions.sql   dim_date, dim_product (+history), dim_location, dim_channel, dim_partner
sql/040_core_facts.sql        7 facts + shipment SKU bridge
sql/050_seed_dim_date.sql     calendar FY2024-25 .. FY2030-31   [Postgres-only]
sql/060_ref_partner_channel.sql  migration: partner-type -> channel link, extra GST states
sql/065_meta_audit_failed_loads.sql  migration: failed loads are audited even before a date is read
sql/070_raw_tables.sql        GENERATED raw landing tables (one per source, all TEXT)
sql/080_context_registers.sql business rules, process map, gaps, coverage, source notes, lineage, data dictionary
sql/085_core_v2.sql           core v2 (replaces 030/040): stock ledger, consignment, orders, receipts, returns bridge
sql/090_insight.sql           agent outputs: runs, forecasts, recommendations (+ human decision), alerts
sql/095_column_definitions.sql (historical) first column definitions
sql/100_staging_infra.sql     transform run log, parsing helpers, unclassified movement types
sql/105_goods_receipt_grain.sql receipts as the PO report states them (one row per PO line + receipt numbers)
sql/110_po_document_type.sql  schema 2.3: PO 'Document Remark' (Purchase / Return) -> document_type + confirmation switch
sql/120_supply_dashboard_fixes.sql schema 2.4: ERP item master source, as-of-assumed flag, courier groups
sql/130_shipment_sales_link.sql schema 2.5: shipments linked to ERP bills by invoice, order number or AWB
sql/140_bill_financial_year.sql schema 2.6: bill identity includes the financial year
sql/150_shipment_sku_quantity_rules.sql schema 2.7: ONE_EACH / REMAINDER quantities for multi-SKU dispatch rows
sql/160_cost_and_category.sql schema 2.8: product unit cost (stock valued at cost); highest-MRP and item-master category rules
sql/170_goods_receipt_location.sql schema 2.9: goods receipts placed at Bagru (BR-032)
sql/180_po_remark_confirmed.sql schema 2.10: BR-031 confirmed (Purchase vs Return lines)
sql/190_stock_history.sql     schema 2.11: month-end stock history, opening stock (BR-033), stock movement check
sql/200_po_export_date.sql    schema 2.12: Pending PO exports dated 26 Sep 2026 (file metadata)
sql/210_return_reasons.sql    schema 2.13: Amazon FBA customer returns (return reasons)
sql/220_grn_register.sql      schema 2.14: ERP goods-receipt register (receipts with their own dates)
sql/230_store_status.sql      schema 2.15: store status sheet; 'SIS' operator for partner stock locations
sql/240_agents.sql            schema 2.16: agent runner (alert rules, events, thresholds)
sql/250_review_sources.sql    schema 2.17: Amazon seller-fulfilled returns; ERP document-wise stock movement summary
sql/990_column_definitions.sql GENERATED, always last: a definition on every core / insight column
transform/                    the build: python -m transform run <db>; transform/sql/*.sql run in order
tests/test_transform.py       8 transform tests (rerun stability, quality gate rollback, safety switch, ledger rules)
seeds/ref_code_mapping.csv    fixed translations: PO statuses, product types, charge codes, placeholders
loader/seeds.py               seed loader: registers are upserted and never deleted; mappings replaced
tests/test_seeds.py           6 seed-loader tests
loader/                       file loader (python -m loader ...), contracts/*.json = expected file layouts
tests/test_loader.py          49 loader tests (rejections, atomicity, retries, stock-report checks)
tests/sample_manifest.tsv     the sample files and the as-of dates used for them
load_seeds.sh                 loads seeds/*.csv into ref (one transaction, repeatable)
seeds/build_ref_seeds.py      single definition of all location / channel mappings -> CSVs
seeds/meta_*.csv              rules, processes, gaps, source notes, lineage (reviewed, in git)
seeds/ref_partner_*.csv       partner types, default rules, partner list (maintained directly)
seeds/coverage_check.py       fails if any location / channel value in the source files is unmapped
seeds/build_review_workbook.py  builds the business review workbook from the same definition
tests/test_schema.sql         78 accept/reject tests (need the seeds loaded), runs in a rolled-back transaction
```

## Build on your laptop

```bash
createdb ellementry_dw
bash build_db.sh ellementry_dw
bash load_seeds.sh ellementry_dw                                          # reference mappings
psql -d ellementry_dw -v ON_ERROR_STOP=1 -f tests/test_schema.sql    # expect: 78 of 78 tests passed
python3 seeds/coverage_check.py                                        # expect: MISSING = 0
```

`build_db.sh` runs each file in a single transaction, so a failure never leaves half a file applied.
It is meant for a fresh database. Once real data is loaded, schema changes must go through
numbered migration files (e.g. `060_add_x.sql`), never by editing an applied file.

## Rules that keep this safe in production

1. Data flows one way only: raw -> stg -> core -> mart. Nothing writes backwards.
2. Nothing loads unless its source is registered in `meta.source_registry`, with an explicit date format.
3. Every row carries `batch_id`; the same file can't be loaded twice.
4. Unmatched SKUs / locations / channels / partners map to key `-1`, never dropped, always counted by a DQ check.
5. Business definitions (what counts as revenue, sellable stock, in-transit) live only in `mart` views.
6. Mappings live in `ref`, edited as CSV in git, reviewed before loading.
7. No customer PII in `core` or `mart`.

## Loading files (raw layer)

```bash
pip install -r requirements.txt
export PGDATABASE=ellementry_dw          # plus PGHOST / PGUSER / PGPASSWORD if needed

python -m loader sources                                        # what can be loaded, and which need --as-of
python -m loader load ERP_RETAIL_SALES  Retail_Sales_....xlsx --dry-run   # check only, writes nothing
python -m loader load ERP_RETAIL_SALES  Retail_Sales_....xlsx
python -m loader load ERP_INVENTORY_SNAPSHOT Inventory_report.xls --as-of 2026-09-15
python -m loader batches                                        # what has been loaded
```

What the loader guarantees:

- **Nothing changes on the way in.** Every cell lands as text exactly as in the file: no trimming,
  no rounding, IDs never become `1.2E+11` or `124118580.0`, typed text dates stay as typed.
- **A file must match its contract** (`loader/contracts/<SOURCE>.json`): right sheet, every expected
  column, no unexpected columns, no data on other sheets, no values beyond the last header.
  Column order may change; names may not.
- **The stock report must add up**: every row to its Total, every location column to the report's
  grand-total row, one single day, and every location in the report filter is compared with the
  columns present. Otherwise nothing is loaded.
- **All-or-nothing.** Rows, audit record and checks commit together. A rejected or failed attempt is
  still recorded as FAILED with the reason (`python -m loader batches`) and can be retried.
- **No double loads.** The same file cannot be loaded twice (exit code 3).
- **Snapshot / state / master files need `--as-of`** (the date the export represents). The loader
  rejects the file if the report states a different date, or if it contains dates after it.

Exit codes: 0 ok · 1 file rejected · 2 refused (usage) · 3 already loaded · 4 unexpected error.

### When the ERP changes an export
The loader will reject the new file and list exactly which columns differ. Then, deliberately:
1. update `loader/build_contracts.py` (or the contract JSON) for that source,
2. `python -m loader.generate_raw_ddl`, and write a migration for the raw table change,
3. review both in git, re-run `pytest`, then load.

### Running the tests
```bash
createdb dw_test && bash build_db.sh dw_test                        # disposable database
DW_TEST_DATABASE=dw_test DW_SAMPLE_DIR=/path/to/samples pytest -q # expect: 49 passed
```
Without `DW_TEST_DATABASE` only the pure tests run (the database tests are skipped, not failed).

### Raw layer is restricted
Raw tables hold customer PII exactly as exported. Give dashboards and agents access to `mart`
(and `core` if needed) only, never to `raw`.

### Roles and owners (`sql/995_roles.sql`, schema 2.31)
`995_roles.sql` holds the roles and grants in code (security review S7): `ellementry_metrics` may connect and
SELECT every `mart` view (new ones through `dw_owner`'s default privileges) and nothing else; `ellementry_app` keeps
the `app` schema; PUBLIC loses CONNECT and every warehouse schema. It also gives every warehouse object to `dw_owner`.
It creates missing roles without a password (set one with `\password`, or use peer authentication), and must run as a
superuser. It is safe to run again: do so after any migration applied as `postgres`, so new objects go to `dw_owner`.

The transform keeps the owners right: when the login may become `dw_owner` (a superuser such as `postgres`, or a member)
and every warehouse object already belongs to `dw_owner`, it runs `SET ROLE dw_owner` before building, so the `stg`
tables it re-creates and any new view are `dw_owner`'s. Otherwise it builds as the login, as before, and prints a note.

## On the Linux server
- Run the daily job and `dw.py` as a dedicated system user (e.g. `ellementry`), never as root, and connect to
  PostgreSQL as `dw_owner` (peer authentication: no password file needed).
- Set `umask 077` for that user (in the systemd unit: `UMask=0077`), so exports, logs and backups are readable by it
  only. On Linux `dw.py backup` already makes a new backup folder 0700 and the dump 0600, and `loader.inbox_sync`
  does the same for what it files under `exports/` (`_originals`, `_collected`, the filed copies, a new `MANIFEST.tsv`).
- Encrypt a backup before any copy leaves the server (it holds customer data). With `age` (the private key is kept off
  the server):
  ```bash
  age -r age1...recipient-public-key... -o ellementry_dw_2026-12-02.dump.age ellementry_dw_2026-12-02.dump
  # or with gpg:  gpg --encrypt --recipient backups@example.com ellementry_dw_2026-12-02.dump
  ```
  Copy only the `.age` / `.gpg` file; restore with `age -d -i key.txt -o x.dump x.dump.age`, then `pg_restore`.

## Context registers (v2.0)

The knowledge that used to live only in people's heads is data:

| Table | Holds |
| --- | --- |
| `meta.business_rule` | Numbered rules (BR-001...), who confirmed each and how (business, data evidence, design, design approval) |
| `meta.source_note` | What only the person handling a file knows: column meanings, traps, export quirks |
| `meta.business_process` | The process map: every process the agents need, its table, build phase and coverage |
| `meta.data_gap` | Every gap between the target design and today's data, with owner and how to fill it |
| `meta.process_coverage` | Coverage per process per month, so dashboards say "no data" instead of 0 |
| `meta.column_dictionary` | View: every warehouse column with definition, lineage and rules |

Rules, processes, gaps and notes are **never deleted**: retire, close or supersede them in the CSV.
The seed loader refuses a CSV that drops one.

**Safety switch:** `meta.pipeline_setting.partner_list_complete` stays `false` until the business
confirms the partner list holds every B2B, franchise, SIS, quick-commerce, group and factory name.
While false, unlisted names stay UNCLASSIFIED instead of being classified by elimination.

**PO document type (2.3):** the Pending PO export's `Document Remark` says Purchase or Return on every
line. It is stored (`core.fact_purchase_order_line.document_type`, shown in `v_open_purchase_orders` and
`v_supplier_lead_time`) but decides nothing until the business confirms rule BR-031 and
`meta.pipeline_setting.po_document_remark_confirmed` is set to `true`. Then Return lines are treated as
return-inwards (BR-013): left out of open POs and lead times, and placed in the ledger as RETURN_INWARD.
PO exports are per financial year: per PO number the latest export holding it is current, so loading
FY 25-26 and FY 26-27 keeps both. Exports without the column (37 columns) are refused: re-export them.
Existing database: apply `sql/110_po_document_type.sql`, then the regenerated `sql/990_column_definitions.sql`.

### Adding a column to core or insight
Add its definition to `seeds/column_definitions.tsv`, then regenerate `sql/095_column_definitions.sql`
(`python seeds/generate_column_definitions.py <db built with every migration except 990>`, writes `sql/990_column_definitions.sql`); the schema tests fail on any
column without a definition.

## Building the warehouse (transform)

```bash
python -m transform run ellementry_dw          # after loading files; ~10 s on the samples
```

One run rebuilds staging, core facts, the stock ledger, quality checks, coverage and mart views
**in a single transaction**:

- Dimensions keep their keys between runs (upserted by natural key); facts are rebuilt.
- **Quality gate:** checks marked ERROR (rows and values reconcile exactly to source; ledger signs
  match movement types; stock totals match) must pass, or the whole run is rolled back and the
  previous build stays in place. Exit code 1. The failed attempt is logged in `meta.transform_run`.
- WARN checks (unmatched values, unclassified partners, cut-off exclusions, ledger rows that could
  not be placed...) are listed after the run and in `mart.v_data_quality_latest`.
- The period comes from `meta.pipeline_setting` (`prototype_period_start` / `_end`); moving the
  cut-off is a setting change, not a code change.

What the build never does: guess. A movement whose location is unknown is not placed; a quantity
the source does not state per item stays empty; an unlisted partner stays UNCLASSIFIED until the
partner list is confirmed complete. Each of these is counted and reported.

## Agents (schema 2.16)

```bash
python dw.py agents run all            # after every successful transform run; or: stock | operations
DW_DATABASE=<copy> python dw.py pytest -q tests/test_agents.py   # 14 tests on a restored, disposable copy
```

Rules in `agents/rules.py` (one SQL query each), switched on in `insight.alert_rule.is_active`: STK-A01 stock-out with demand, STK-A02 low cover (`stock.low_cover_days`), OPS-A02 purchase order overdue (`ops.po_overdue_critical_days`). Each run: preconditions (latest build SUCCEEDED, no ERROR check, settings valid), one `insight.model_run`, alerts in one transaction, one open event per condition, auto-resolve. Read through `mart.v_agent_alerts`, `v_agent_rules`, `v_agent_runs`. Thresholds are PRD-001 PROPOSED values until the business confirms them.

Views for dashboards and agents (`mart` schema): `v_net_sales_daily`, `v_stock_position_latest`,
`v_days_of_cover`, `v_transfer_in_transit`, `v_open_purchase_orders`, `v_supplier_lead_time`,
`v_returns_daily`, `v_partner_review`, `v_data_coverage`, `v_data_quality_latest`.

Transform tests need a disposable, loaded database:
```bash
DW_TRANSFORM_DB=<db> pytest -q tests/test_transform.py          # expect: 8 passed (~3 min)
```

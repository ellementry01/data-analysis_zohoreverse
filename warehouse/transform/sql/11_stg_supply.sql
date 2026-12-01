-- =============================================================================
-- 11  Staging: stock transfers, purchase orders, platform sell-out, stock snapshots.
-- =============================================================================

-- 26 Nov 2026: documents missing from the stock-transfer files (they end 15 Sep 2026) come from Expand's Issue to Channel /
-- Receipt from Channel reports (daily export). Issue to Channel = the transfer OUT file exactly on the documents both have
-- (622 of 622 documents, 3,706 of 3,706 lines); its ISSUETOCHANNEL is the old CONTACTNAME plus ' (code)'. Receipt from
-- Channel repeats a line once per scan: the largest NETQTY per document x SKU is the received quantity (3,032 of 3,034 lines
-- of the transfer IN file). A document in a transfer file is always taken from that file.
DROP TABLE IF EXISTS stg.transfer_out;
CREATE TABLE stg.transfer_out AS
WITH src AS (
    SELECT r.*, max(r.batch_id) OVER (PARTITION BY btrim(r.docnum)) AS latest_batch
    FROM raw.erp_stock_transfer_out r JOIN meta.load_batch b ON b.batch_id = r.batch_id AND b.status = 'LOADED'),
iss AS (
    SELECT r.*, max(r.batch_id) OVER (PARTITION BY btrim(r.docnum)) AS latest_batch
    FROM raw.erp_issue_to_channel r JOIN meta.load_batch b ON b.batch_id = r.batch_id AND b.status = 'LOADED'),
iss_line AS (   -- one line per document x SKU (the report has a row per bin)
    SELECT min(i.batch_id) AS batch_id, min(i.source_row_number) AS source_row_number, btrim(i.docnum) AS docnum, i.prodnum,
           min(i.docopendate) AS docopendate, btrim(regexp_replace(min(i.issuetochannel), '\([^()]*\)\s*$', '')) AS contact_name,
           sum(stg.num(i.storeqty)) AS qty, max(stg.num(i.rate)) AS rate, sum(stg.num(i.amount)) AS amount, min(i.prodname) AS prodname
    FROM iss i
    WHERE i.batch_id = i.latest_batch
      AND NOT EXISTS (SELECT 1 FROM src o WHERE btrim(o.docnum) = btrim(i.docnum))
    GROUP BY btrim(i.docnum), i.prodnum)
SELECT 'ERP_STOCK_TRANSFER_OUT'::text AS source_name, s.batch_id, s.source_row_number, btrim(s.docnum) AS document_number, stg.doc_prefix(s.docnum) AS doc_prefix,
       s.prodnum AS source_sku_code, stg.sku(s.prodnum) AS sku_code,
       row_number() OVER (PARTITION BY s.batch_id, btrim(s.docnum), stg.sku(s.prodnum) ORDER BY s.source_row_number) AS line_occurrence,
       stg.ts(s.docopendate)::DATE AS document_date, btrim(s.contactname) AS contact_name,
       abs(stg.num(s.prodtransqty)) AS quantity, stg.num(s.rate) AS unit_rate, abs(stg.num(s.prodtransvalue)) AS transfer_value,
       nullif(btrim(s.docstatusname), '') AS document_status, s.prodname AS product_name, nullif(btrim(s.prodtypename), '') AS product_type,
       s.docopendate AS document_date_raw
FROM src s WHERE s.batch_id = s.latest_batch
UNION ALL
SELECT 'ERP_ISSUE_TO_CHANNEL', i.batch_id, i.source_row_number, i.docnum, stg.doc_prefix(i.docnum), i.prodnum, stg.sku(i.prodnum),
       1, stg.ts(i.docopendate)::DATE, i.contact_name, abs(i.qty), i.rate, abs(i.amount), NULL, i.prodname, NULL, i.docopendate
FROM iss_line i;

DROP TABLE IF EXISTS stg.transfer_in;
CREATE TABLE stg.transfer_in AS
WITH src AS (
    SELECT r.*, max(r.batch_id) OVER (PARTITION BY btrim(r.docnum)) AS latest_batch
    FROM raw.erp_stock_transfer_in r JOIN meta.load_batch b ON b.batch_id = r.batch_id AND b.status = 'LOADED'),
rec AS (
    SELECT r.*, max(r.batch_id) OVER (PARTITION BY btrim(r.docnum)) AS latest_batch
    FROM raw.erp_receipt_from_channel r JOIN meta.load_batch b ON b.batch_id = r.batch_id AND b.status = 'LOADED'),
rec_line AS (   -- one line per document x SKU: the largest NETQTY over the scan rows
    SELECT min(r.batch_id) AS batch_id, min(r.source_row_number) AS source_row_number, btrim(r.docnum) AS docnum, r.prodnum,
           min(r.docopendate) AS docopendate, nullif(btrim(min(r.refno)), '') AS refno,
           btrim(regexp_replace(min(r.receiptfromchannel), '\([^()]*\)\s*$', '')) AS contact_name,
           max(stg.num(r.netqty)) AS qty, max(stg.num(r.rate)) AS rate, min(r.prodname) AS prodname
    FROM rec r
    WHERE r.batch_id = r.latest_batch
      AND NOT EXISTS (SELECT 1 FROM src o WHERE btrim(o.docnum) = btrim(r.docnum))
    GROUP BY btrim(r.docnum), r.prodnum)
SELECT 'ERP_STOCK_TRANSFER_IN'::text AS source_name, s.batch_id, s.source_row_number, btrim(s.docnum) AS document_number,
       s.prodnum AS source_sku_code, stg.sku(s.prodnum) AS sku_code,
       row_number() OVER (PARTITION BY s.batch_id, btrim(s.docnum), stg.sku(s.prodnum) ORDER BY s.source_row_number) AS line_occurrence,
       stg.ts(s.docopendate)::DATE AS document_date, nullif(btrim(s.refdocnum1), '') AS linked_outward_document,
       btrim(s.contactname) AS contact_name,
       abs(stg.num(s.prodtransqty)) AS quantity, stg.num(s.rate) AS unit_rate, abs(stg.num(s.prodtransvalue)) AS transfer_value,
       nullif(btrim(s.docstatusname), '') AS document_status, s.prodname AS product_name, nullif(btrim(s.prodtypename), '') AS product_type,
       s.docopendate AS document_date_raw
FROM src s WHERE s.batch_id = s.latest_batch
UNION ALL
SELECT 'ERP_RECEIPT_FROM_CHANNEL', r.batch_id, r.source_row_number, r.docnum, r.prodnum, stg.sku(r.prodnum), 1,
       stg.ts(r.docopendate)::DATE, r.refno, r.contact_name, abs(r.qty), r.rate, abs(r.qty) * r.rate, NULL, r.prodname, NULL,
       r.docopendate
FROM rec_line r;

-- PO report is a state snapshot, exported once per financial year. Per PO number, the latest export
-- holding it (by as-of date, then batch) is current: exports of different years coexist and a re-export
-- replaces the earlier state of the same POs. (Before 2.3 only the single latest export was read, which
-- silently dropped every PO of an earlier year's file.)
-- document_type is the export's Document Remark as stated; it decides nothing until BR-031 is confirmed.
DROP TABLE IF EXISTS stg.purchase_order;
CREATE TABLE stg.purchase_order AS
-- 2.20: the daily export's Pending PO in Expand's own layout (ERP_PENDING_PO) is read next to the hand-edited files
-- (ERP_PURCHASE_ORDER); per PO number the newest export wins, whichever layout it came in. The raw layout has no Document
-- Remark: the type is then the one earlier exports gave the same PO, else the one all the supplier's POs have, else PURCHASE
-- (BR-031's fallback; on 25 Nov 2026 every supplier's POs had a single type).
WITH b AS (SELECT batch_id, as_of_date FROM meta.load_batch WHERE source_name IN ('ERP_PURCHASE_ORDER', 'ERP_PENDING_PO') AND status = 'LOADED'),
u AS (
    SELECT x.batch_id, x.source_row_number, x.po_no, x.sku_no, x.po_open_date, x.po_due_date, x.contactname, x.prodtypename,
           x.category, x.sub_category, x.product_description, x.uom, x.order_qty, x.grn_qty, x.returned_qty, x.po_pending_qty,
           x.purchase_price, x.purchase_amount, x.returned_value, x.status, x.currencycode, x.grnnum, x.grndocopendate, x.document_remark
    FROM raw.erp_purchase_order x
    UNION ALL
    SELECT y.batch_id, y.source_row_number, y.docnum, y.prodnum, y.docopendate, y.docduedate, y.contactname, y.prodtypename,
           y.category, y.sub_category, coalesce(nullif(btrim(y.proddesc), ''), y.products_name), y.uom, y.orderqty, y.grnqty, y.returned_qty,
           y.pending, y.purchaseprice, y.purchase_amount, y.returned_value, y.status, y.currencycode, y.grnnum, y.grndocopendate, NULL
    FROM raw.erp_pending_po y),
r AS (
    SELECT u.*, b.as_of_date,
           first_value(u.batch_id) OVER (PARTITION BY btrim(u.po_no) ORDER BY b.as_of_date DESC, u.batch_id DESC) AS current_batch
    FROM u JOIN b ON b.batch_id = u.batch_id),
remark AS (SELECT u.*, CASE upper(btrim(u.document_remark)) WHEN 'PURCHASE' THEN 'PURCHASE' WHEN 'RETURN' THEN 'RETURN' END AS dtype FROM u),
po_type AS (SELECT btrim(po_no) AS po_number, min(dtype) AS dtype FROM remark WHERE dtype IS NOT NULL
            GROUP BY 1 HAVING count(DISTINCT dtype) = 1),
supplier_type AS (SELECT btrim(contactname) AS contact_name, min(dtype) AS dtype FROM remark WHERE dtype IS NOT NULL
                  GROUP BY 1 HAVING count(DISTINCT dtype) = 1)
SELECT r.batch_id, r.source_row_number, r.as_of_date,
       btrim(r.po_no) AS po_number, r.sku_no AS source_sku_code, stg.sku(r.sku_no) AS sku_code,
       row_number() OVER (PARTITION BY btrim(r.po_no), stg.sku(r.sku_no) ORDER BY r.source_row_number) AS line_occurrence,
       stg.ts(r.po_open_date)::DATE AS po_date, stg.ts(r.po_due_date)::DATE AS due_date,
       btrim(r.contactname) AS contact_name, nullif(btrim(r.prodtypename), '') AS product_type,
       nullif(btrim(r.category), '') AS category, nullif(btrim(r.sub_category), '') AS sub_category,
       r.product_description AS product_name, nullif(btrim(r.uom), '') AS uom,
       stg.num(r.order_qty) AS order_qty, stg.num(r.grn_qty) AS received_qty, stg.num(r.returned_qty) AS returned_qty,
       stg.num(r.po_pending_qty) AS pending_qty, stg.num(r.purchase_price) AS purchase_price,
       stg.num(r.purchase_amount) AS purchase_amount, stg.num(r.returned_value) AS returned_value,
       btrim(r.status) AS po_status_raw, nullif(btrim(r.currencycode), '') AS currency_code,
       nullif(btrim(r.grnnum), '') AS grn_number, stg.ts(r.grndocopendate)::DATE AS grn_date,
       r.po_open_date AS po_date_raw,
       CASE WHEN r.document_remark IS NOT NULL THEN
                 CASE upper(btrim(r.document_remark)) WHEN 'PURCHASE' THEN 'PURCHASE' WHEN 'RETURN' THEN 'RETURN' ELSE 'UNKNOWN' END
            ELSE coalesce(pt.dtype, st.dtype, 'PURCHASE') END AS document_type,
       CASE WHEN r.document_remark IS NOT NULL THEN 'PO_REMARK' WHEN pt.dtype IS NOT NULL THEN 'EARLIER_EXPORT'
            WHEN st.dtype IS NOT NULL THEN 'SUPPLIER_POS' ELSE 'DEFAULT_PURCHASE' END AS document_type_basis,
       r.document_remark AS document_remark_raw
FROM r
LEFT JOIN po_type pt ON pt.po_number = btrim(r.po_no)
LEFT JOIN supplier_type st ON st.contact_name = btrim(r.contactname)
WHERE r.batch_id = r.current_batch;

DROP TABLE IF EXISTS stg.blinkit_sales;
CREATE TABLE stg.blinkit_sales AS
WITH src AS (
    SELECT r.*, max(r.batch_id) OVER (PARTITION BY btrim(r.order_id), btrim(r.item_id)) AS latest_batch
    FROM raw.blinkit_sales r JOIN meta.load_batch b ON b.batch_id = r.batch_id AND b.status = 'LOADED')
SELECT s.batch_id, s.source_row_number, btrim(s.order_id) AS order_id, btrim(s.item_id) AS item_id,
       s.elle_sku AS source_sku_code, stg.sku(s.elle_sku) AS sku_code,
       stg.any_date(s.order_date) AS order_date, stg.sku(s.order_status) AS order_status,
       nullif(btrim(s.supply_city), '') AS supply_city,
       stg.num(s.quantity) AS quantity, stg.num(s.mrp_rs) AS unit_mrp,
       stg.num(s.total_gross_bill_amount) AS selling_value,               -- = quantity x selling price (verified)
       stg.num(s.total_tax) AS tax_amount, nullif(btrim(s.upc), '') AS ean_code, s.product_name
FROM src s WHERE s.batch_id = s.latest_batch;

DROP TABLE IF EXISTS stg.instamart_sales;
CREATE TABLE stg.instamart_sales AS
WITH src AS (
    SELECT r.*, max(r.batch_id) OVER (PARTITION BY stg.any_date(r.ordered_date)) AS latest_batch
    FROM raw.instamart_sales r JOIN meta.load_batch b ON b.batch_id = r.batch_id AND b.status = 'LOADED')
SELECT s.batch_id, s.source_row_number, stg.any_date(s.ordered_date) AS order_date, btrim(s.store_id) AS store_id,
       nullif(btrim(s.city), '') AS city, btrim(s.item_code) AS item_id,
       s.elle_sku AS source_sku_code, stg.sku(s.elle_sku) AS sku_code,
       stg.num(s.units_sold) AS units_sold, stg.num(s.combo_units_sold) AS combo_units_sold,
       stg.num(s.base_mrp) AS unit_mrp, stg.num(s.gmv) AS gmv, s.product_name
FROM src s WHERE s.batch_id = s.latest_batch;

-- Stock snapshots: per source and as-of date, the latest batch wins.
DROP TABLE IF EXISTS stg.inventory_snapshot;
CREATE TABLE stg.inventory_snapshot AS
WITH b AS (SELECT DISTINCT ON (source_name, as_of_date) source_name, batch_id, as_of_date FROM meta.load_batch
           WHERE source_name IN ('ERP_INVENTORY_SNAPSHOT','BLINKIT_INVENTORY','INSTAMART_INVENTORY','FRANCHISE_INVENTORY_SNAPSHOT') AND status = 'LOADED'
           ORDER BY source_name, as_of_date, batch_id DESC)
SELECT 'ERP_INVENTORY_SNAPSHOT'::VARCHAR(60) AS source_name, r.batch_id, b.as_of_date AS snapshot_date,
       btrim(r.location_header) AS location_value, r.prod_num AS source_sku_code, stg.sku(r.prod_num) AS sku_code,
       stg.num(r.qty) AS on_hand_qty, NULL::NUMERIC AS sellable_qty, NULL::NUMERIC AS unsellable_qty, NULL::NUMERIC AS in_transit_qty,
       NULL::NUMERIC AS incoming_qty, NULL::NUMERIC AS damaged_qty, NULL::NUMERIC AS lost_qty, NULL::NUMERIC AS expired_qty,
       NULL::NUMERIC AS recalled_qty, NULL::NUMERIC AS net_scheduled_qty, stg.num(r.active_mrp) AS unit_mrp,
       r.prod_name AS product_name, nullif(btrim(r.prod_type), '') AS product_type, nullif(btrim(r.unit), '') AS uom,
       nullif(btrim(r.prod_category), '') AS category, r.qty AS on_hand_raw
FROM raw.erp_inventory_snapshot r JOIN b ON b.batch_id = r.batch_id
UNION ALL
SELECT 'BLINKIT_INVENTORY', r.batch_id, b.as_of_date, btrim(r.warehouse_facility_name),
       coalesce(nullif(btrim(r.sku), ''), 'BLINKIT:' || btrim(r.item_id)), stg.sku(r.sku),   -- no SKU yet: the platform id (2.24)
       coalesce(stg.num(r.total_sellable), 0) + coalesce(stg.num(r.total_unsellable), 0),
       stg.num(r.total_sellable),                 -- = warehouse + in-between + darkstore (verified)
       stg.num(r.total_unsellable), stg.num(r.in_between), stg.num(r.incoming_scheduled_inventory),
       stg.num(r.damaged), stg.num(r.lost), stg.num(r.expired), stg.num(r.recalled_inventory),
       stg.num(r.net_scheduled_inventory), NULL, r.item_name, NULL, NULL, NULL, r.total_sellable
FROM raw.blinkit_inventory r JOIN b ON b.batch_id = r.batch_id
UNION ALL
SELECT 'INSTAMART_INVENTORY', r.batch_id, b.as_of_date, btrim(r.facilityname),
       coalesce(nullif(btrim(r.elle_sku), ''), 'INSTAMART:' || btrim(r.skucode)), stg.sku(r.elle_sku),   -- 2.24
       stg.num(r.warehouseqtyavailable), stg.num(r.warehouseqtyavailable), NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL,
       r.skudescription, NULL, NULL, NULL, r.warehouseqtyavailable
FROM raw.instamart_inventory r JOIN b ON b.batch_id = r.batch_id
UNION ALL
-- 2.29: the franchise stores' own count (franchise Expand, same layout as ERP_INVENTORY_SNAPSHOT). Shown beside our rebuilt
-- partner stock (mart.v_franchise_stock_check), never used as our stock.
SELECT 'FRANCHISE_INVENTORY_SNAPSHOT', r.batch_id, b.as_of_date, btrim(r.location_header), r.prod_num, stg.sku(r.prod_num),
       stg.num(r.qty), NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, stg.num(r.active_mrp),
       r.prod_name, nullif(btrim(r.prod_type), ''), nullif(btrim(r.unit), ''), nullif(btrim(r.prod_category), ''), r.qty
FROM raw.franchise_inventory_snapshot r JOIN b ON b.batch_id = r.batch_id;

-- 2.29 (owner, 1 Dec 2026): the franchise stores' own Expand. Retail Sales = each store's bills to its customers (the
-- sell-out); per bill number and financial year the latest file wins (bill numbers are unique across the stores).
DROP TABLE IF EXISTS stg.franchise_retail_sales;
CREATE TABLE stg.franchise_retail_sales AS
WITH src AS (
    SELECT r.*, coalesce(extract(year FROM stg.ts(r.billdate)::DATE - INTERVAL '3 months')::INT, 0) AS bill_fy_start,
           max(r.batch_id) OVER (PARTITION BY btrim(r.billnum), coalesce(extract(year FROM stg.ts(r.billdate)::DATE - INTERVAL '3 months')::INT, 0)) AS latest_batch
    FROM raw.franchise_retail_sales r JOIN meta.load_batch b ON b.batch_id = r.batch_id AND b.status = 'LOADED')
SELECT s.batch_id, s.source_row_number, btrim(s.billnum) AS bill_number, s.bill_fy_start::SMALLINT AS bill_fy_start,
       stg.ts(s.billdate)::DATE AS bill_date, btrim(s.channelname) AS store, s.prodnum AS source_sku_code, stg.sku(s.prodnum) AS sku_code,
       stg.num(s.prodcontactqty) AS quantity, stg.num(s.prodmrp) AS unit_mrp, stg.num(s.proddocvalue) AS doc_value   -- excl. GST (BR-002)
FROM src s WHERE s.batch_id = s.latest_batch;

-- Customer returns at the stores. The report names no store: the store is the one that issued the original bill
-- (BILLNUM + its financial year, found in the stores' sales); returns of bills before the loaded period stay unplaced.
DROP TABLE IF EXISTS stg.franchise_retail_return;
CREATE TABLE stg.franchise_retail_return AS
WITH src AS (
    SELECT r.*, coalesce(extract(year FROM stg.ts(r.returndate)::DATE - INTERVAL '3 months')::INT, 0) AS return_fy_start,
           max(r.batch_id) OVER (PARTITION BY btrim(r.returnnum), coalesce(extract(year FROM stg.ts(r.returndate)::DATE - INTERVAL '3 months')::INT, 0)) AS latest_batch
    FROM raw.franchise_retail_return r JOIN meta.load_batch b ON b.batch_id = r.batch_id AND b.status = 'LOADED')
SELECT s.batch_id, s.source_row_number, btrim(s.returnnum) AS return_number, stg.ts(s.returndate)::DATE AS return_date,
       btrim(s.billnum) AS bill_number,
       (SELECT min(f.store) FROM stg.franchise_retail_sales f WHERE f.bill_number = btrim(s.billnum)
          AND f.bill_fy_start = extract(year FROM stg.ts(s.billdate)::DATE - INTERVAL '3 months')::INT) AS store,
       s.prodnum AS source_sku_code, stg.sku(s.prodnum) AS sku_code, stg.num(s.prodcontactqty) AS quantity,
       stg.num(s.proddocvalue) AS doc_value
FROM src s WHERE s.batch_id = s.latest_batch;

-- ERP item master (Product Master List): latest loaded export only. Fills product attributes no better source holds.
DROP TABLE IF EXISTS stg.item_master;
CREATE TABLE stg.item_master AS
SELECT DISTINCT ON (stg.sku(r.sku_no)) r.batch_id, r.source_row_number, b.as_of_date, r.sku_no AS source_sku_code, stg.sku(r.sku_no) AS sku_code,
       nullif(btrim(r.prodname), '') AS product_name, nullif(btrim(r.prodtypename), '') AS product_type,
       nullif(btrim(r.category), '') AS category, nullif(btrim(r.subcategory), '') AS sub_category,
       nullif(btrim(r.prodhsncode), '') AS hsn_code, nullif(btrim(r.uomname), '') AS uom, nullif(btrim(r.ean13), '') AS ean_code,
       nullif(stg.num(r.mrp), 0) AS mrp, stg.num(r.cost) AS cost, nullif(btrim(r.active_inactive), '') AS active_status
FROM raw.erp_item_master r
JOIN meta.load_batch b ON b.batch_id = r.batch_id
WHERE b.batch_id = (SELECT batch_id FROM meta.load_batch WHERE source_name = 'ERP_ITEM_MASTER' AND status = 'LOADED'
                    ORDER BY as_of_date DESC, batch_id DESC LIMIT 1)
  AND nullif(btrim(r.sku_no), '') IS NOT NULL
ORDER BY stg.sku(r.sku_no), r.source_row_number;

-- ERP goods-receipt register (2.14): one row per GRN line; per GRN number the latest loaded file wins.
DROP TABLE IF EXISTS stg.grn_register;
CREATE TABLE stg.grn_register AS
WITH src AS (
    SELECT r.*, max(r.batch_id) OVER (PARTITION BY btrim(r.grn_no)) AS latest_batch
    FROM raw.erp_grn_register r JOIN meta.load_batch b ON b.batch_id = r.batch_id AND b.status = 'LOADED')
SELECT s.batch_id, s.source_row_number, btrim(s.grn_no) AS grn_number, stg.any_date(s.grn_date) AS grn_date,
       nullif(btrim(s.supplier), '') AS supplier_name, nullif(btrim(s.po_no), '') AS po_number, stg.any_date(s.po_date) AS po_date,
       s.product_no AS source_sku_code, stg.sku(s.product_no) AS sku_code, nullif(btrim(s.product_description), '') AS product_name,
       stg.num(s.received_quantity) AS received_qty, stg.num(s.rate) AS rate, stg.num(s.amount) AS amount
FROM src s WHERE s.batch_id = s.latest_batch;

-- ERP Document Wise Stock Movement (2.17): units per product and document type for one period. The newest load of a
-- period wins. OPENING and CLOSING are balances, not movements: left out here.
DROP TABLE IF EXISTS stg.erp_doc_stock_movement;
CREATE TABLE stg.erp_doc_stock_movement AS
WITH src AS (
    SELECT r.*, max(r.batch_id) OVER (PARTITION BY btrim(r.period_from), btrim(r.period_to)) AS latest_batch
    FROM raw.erp_doc_stock_movement r JOIN meta.load_batch b ON b.batch_id = r.batch_id AND b.status = 'LOADED')
SELECT batch_id, source_row_number, btrim(period_from)::DATE AS period_from, btrim(period_to)::DATE AS period_to,
       btrim(product_no) AS source_sku_code, stg.sku(product_no) AS sku_code, btrim(document_type) AS document_type,
       stg.num(quantity) AS quantity, stg.num(value) AS value_amount
FROM src WHERE batch_id = latest_batch AND upper(btrim(document_type)) NOT IN ('OPENING', 'CLOSING');

-- Team reorder sheet (2.18, SKU_PLANNING_MASTER): planning fields per product for the sheet date (--as-of). The newest
-- load of a sheet date wins. MOQ 0 or empty = none; MLT that is not a whole number of days (e.g. 'NOT') = none.
DROP TABLE IF EXISTS stg.sku_planning_master;
CREATE TABLE stg.sku_planning_master AS
WITH src AS (
    SELECT r.*, b.as_of_date, max(r.batch_id) OVER (PARTITION BY b.as_of_date) AS latest_batch
    FROM raw.sku_planning_master r JOIN meta.load_batch b ON b.batch_id = r.batch_id AND b.status = 'LOADED')
SELECT batch_id, source_row_number, as_of_date, btrim(sku) AS source_sku_code, stg.sku(sku) AS sku_code,
       nullif(btrim(list_group), '') AS list_group, nullif(btrim(top_40), '') IS NOT NULL AS is_top_40,
       upper(nullif(btrim(grade), '')) AS grade,
       coalesce(lower(btrim(amazon_now)) = 'yes', FALSE) AS on_amazon_now, coalesce(lower(btrim(instamart)) = 'yes', FALSE) AS on_instamart,
       stg.any_date(launch_date) AS launch_date, stg.sku(replacement_sku) AS replacement_sku_code,
       nullif(btrim(factory), '') AS factory_name,
       CASE WHEN stg.num(moq) > 0 THEN round(stg.num(moq))::INTEGER END AS moq,
       CASE WHEN btrim(mlt_days) ~ '^[0-9]+(\.0+)?$' AND stg.num(mlt_days) > 0 THEN stg.num(mlt_days)::INTEGER END AS mlt_days,
       nullif(btrim(mlt_days), '') AS mlt_as_written,
       stg.num(po_pending) AS sheet_po_pending_qty, stg.any_date(po_delivery_date) AS sheet_po_delivery_date,
       stg.num(warehouse_stock) AS sheet_warehouse_stock
FROM src WHERE batch_id = latest_batch AND stg.sku(sku) IS NOT NULL;

-- Expand Stock Listing Details (2.20): company-wide stock per product; per as-of date the latest batch wins.
DROP TABLE IF EXISTS stg.stock_status;
CREATE TABLE stg.stock_status AS
WITH b AS (SELECT DISTINCT ON (as_of_date) batch_id, as_of_date FROM meta.load_batch
           WHERE source_name = 'ERP_STOCK_LISTING' AND status = 'LOADED' ORDER BY as_of_date, batch_id DESC)
SELECT DISTINCT ON (b.as_of_date, stg.sku(r.product_num))
       r.batch_id, r.source_row_number, b.as_of_date AS snapshot_date, btrim(r.product_num) AS source_sku_code, stg.sku(r.product_num) AS sku_code,
       stg.num(r.qtyinhand) AS qty_in_hand, stg.num(r.usable_stock) AS usable_qty, stg.num(r.unusable_stock) AS unusable_qty,
       stg.num(r.allocated_stock) AS allocated_qty, stg.num(r.stock_available_to_allocate) AS available_to_allocate_qty,
       stg.num(r.totalporeceivable) AS po_receivable_qty, stg.num(r.avgrate) AS average_rate, stg.num(r.closevalue) AS closing_value
FROM raw.erp_stock_listing r JOIN b ON b.batch_id = r.batch_id
WHERE nullif(btrim(r.product_num), '') IS NOT NULL
ORDER BY b.as_of_date, stg.sku(r.product_num), r.source_row_number;

-- Expand Goods InTransit (2.20): per as-of date the latest batch wins. Where the stock is going, and since when, comes from
-- the newest loaded Issue to Channel row of the same document (the report itself has neither).
DROP TABLE IF EXISTS stg.goods_in_transit;
CREATE TABLE stg.goods_in_transit AS
WITH b AS (SELECT DISTINCT ON (as_of_date) batch_id, as_of_date FROM meta.load_batch
           WHERE source_name = 'ERP_GOODS_IN_TRANSIT' AND status = 'LOADED' ORDER BY as_of_date, batch_id DESC),
issue AS (SELECT DISTINCT ON (btrim(i.docnum)) btrim(i.docnum) AS document_number, nullif(btrim(i.issuetochannel), '') AS destination_name,
                 stg.ts(i.docopendate)::DATE AS document_date
          FROM raw.erp_issue_to_channel i JOIN meta.load_batch lb ON lb.batch_id = i.batch_id AND lb.status = 'LOADED'
          ORDER BY btrim(i.docnum), i.batch_id DESC, i.source_row_number)
SELECT r.batch_id, r.source_row_number, b.as_of_date AS snapshot_date, btrim(r.docnum) AS document_number,
       btrim(r.prodnum) AS source_sku_code, stg.sku(r.prodnum) AS sku_code, r.prodname AS product_name,
       stg.num(r.productqty) AS qty, stg.num(r.productvalues) AS value, i.destination_name, i.document_date
FROM raw.erp_goods_in_transit r JOIN b ON b.batch_id = r.batch_id
LEFT JOIN issue i ON i.document_number = btrim(r.docnum)
WHERE nullif(btrim(r.docnum), '') IS NOT NULL;

-- Amazon FBA inventory (2.26, Selling Partner API): Amazon's own count per listing SKU; per as-of date the latest batch wins.
-- Listing SKUs carry suffixes that are not part of our item code (-FBA, -FBA1, __fba, -GBL, _New, -V): stripped, as for
-- the Amazon returns.
DROP TABLE IF EXISTS stg.amazon_fba_inventory;
CREATE TABLE stg.amazon_fba_inventory AS
WITH b AS (SELECT DISTINCT ON (as_of_date) batch_id, as_of_date FROM meta.load_batch
           WHERE source_name = 'AMAZON_FBA_INVENTORY' AND status = 'LOADED' ORDER BY as_of_date, batch_id DESC)
SELECT r.batch_id, r.source_row_number, b.as_of_date AS snapshot_date, btrim(r.sku) AS source_sku_code,
       stg.sku(regexp_replace(btrim(r.sku), '([-_]+(fba[0-9]*|gbl|new|v))+$', '', 'i')) AS sku_code,
       nullif(btrim(r.fnsku), '') AS fnsku, nullif(btrim(r.asin), '') AS asin, nullif(btrim(r.condition), '') AS item_condition,
       stg.num(r.afn_fulfillable_quantity) AS fulfillable_qty, stg.num(r.afn_reserved_quantity) AS reserved_qty,
       stg.num(r.afn_unsellable_quantity) AS unsellable_qty, stg.num(r.afn_researching_quantity) AS researching_qty,
       coalesce(stg.num(r.afn_inbound_working_quantity), 0) + coalesce(stg.num(r.afn_inbound_shipped_quantity), 0)
         + coalesce(stg.num(r.afn_inbound_receiving_quantity), 0) AS inbound_qty,
       stg.num(r.afn_warehouse_quantity) AS warehouse_qty, stg.num(r.afn_total_quantity) AS total_qty
FROM raw.amazon_fba_inventory r JOIN b ON b.batch_id = r.batch_id
WHERE nullif(btrim(r.sku), '') IS NOT NULL;

-- Amazon FBA inventory ledger (2.26): the daily files overlap (the last 7 days), so per ledger day the latest batch wins.
DROP TABLE IF EXISTS stg.amazon_fba_ledger;
CREATE TABLE stg.amazon_fba_ledger AS
WITH src AS (
    SELECT r.*, r."date"::DATE AS ledger_date
    FROM raw.amazon_fba_ledger r JOIN meta.load_batch lb ON lb.batch_id = r.batch_id AND lb.status = 'LOADED'),
ranked AS (SELECT s.*, max(s.batch_id) OVER (PARTITION BY s.ledger_date) AS latest_batch FROM src s)
SELECT batch_id, source_row_number, ledger_date, upper(btrim(location)) AS fulfilment_centre, btrim(msku) AS source_sku_code,
       stg.sku(regexp_replace(btrim(msku), '([-_]+(fba[0-9]*|gbl|new|v))+$', '', 'i')) AS sku_code,
       nullif(btrim(fnsku), '') AS fnsku, upper(btrim(disposition)) AS disposition,
       stg.num(starting_warehouse_balance) AS starting_qty, stg.num(in_transit_between_warehouses) AS in_transit_between_warehouses_qty,
       stg.num(receipts) AS receipts_qty, stg.num(customer_shipments) AS customer_shipments_qty,
       stg.num(customer_returns) AS customer_returns_qty, stg.num(vendor_returns) AS vendor_returns_qty,
       stg.num(warehouse_transfer_in_out) AS warehouse_transfer_qty, stg.num(found) AS found_qty, stg.num(lost) AS lost_qty,
       stg.num(damaged) AS damaged_qty, stg.num(disposed) AS disposed_qty, stg.num(other_events) AS other_events_qty,
       stg.num(unknown_events) AS unknown_events_qty, stg.num(ending_warehouse_balance) AS ending_qty
FROM ranked WHERE batch_id = latest_batch AND nullif(btrim(msku), '') IS NOT NULL;

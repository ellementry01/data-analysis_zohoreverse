-- =============================================================================
-- 70  Mart views: the only layer dashboards and agents read.
-- Business definitions live here, once. All money excludes GST (BR-001).
-- =============================================================================

-- Net sales by day: invoices minus returns (BR-004). Employee exhibition stock is not a sale (BR-011);
-- related-party (Dileep group exports, BR-007) and unclassified lines are kept and labelled, never hidden.
CREATE OR REPLACE VIEW mart.v_net_sales_daily AS
WITH lines AS (
    SELECT bill_date_key AS date_key, channel_key, location_key, product_key, partner_key,
           CASE WHEN is_promotion THEN 0 ELSE quantity END AS units_sold, 0::NUMERIC AS units_returned,
           coalesce(net_sales_amount, 0) AS sales_amount, 0::NUMERIC AS returns_amount,
           (net_amount_method = 'MISSING') AS has_missing_amount,
           CASE WHEN is_promotion THEN quantity ELSE 0 END AS promotion_units          -- owner, 27 Nov 2026: given away, not sold
    FROM core.fact_sales_line
    UNION ALL
    SELECT return_date_key, channel_key, receiving_location_key, product_key, partner_key,
           0, quantity, 0, coalesce(net_return_amount, 0), (net_amount_method = 'MISSING'), 0
    FROM core.fact_return_line)
SELECT d.calendar_date, d.fiscal_year_label, d.fiscal_month, d.month_start_date,
       c.channel_code, c.channel_name, c.sub_channel_name, c.channel_group,
       l.location_code, l.location_name, p.sku_code, p.product_name, p.item_type, p.lifecycle_status, p.category,
       pt.partner_type, pt.is_related_party, pt.is_sale_or_return,
       sum(units_sold) AS units_sold, sum(units_returned) AS units_returned,
       sum(sales_amount) AS gross_sales, sum(returns_amount) AS returns, sum(sales_amount) - sum(returns_amount) AS net_sales,
       bool_or(has_missing_amount) AS has_missing_amount,
       sum(promotion_units) AS promotion_units
FROM lines x
JOIN core.dim_date d ON d.date_key = x.date_key
JOIN core.dim_channel c ON c.channel_key = x.channel_key
JOIN core.dim_location l ON l.location_key = x.location_key
JOIN core.dim_product p ON p.product_key = x.product_key
JOIN core.dim_partner pt ON pt.partner_key = x.partner_key
WHERE NOT pt.is_internal
GROUP BY d.calendar_date, d.fiscal_year_label, d.fiscal_month, d.month_start_date, c.channel_code, c.channel_name, c.sub_channel_name,
         c.channel_group, l.location_code, l.location_name, p.sku_code, p.product_name, p.item_type, p.lifecycle_status, p.category,
         pt.partner_type, pt.is_related_party, pt.is_sale_or_return;

-- 2.8: stock is valued at cost (stock_value_cost; unit cost from the ERP item master). MRP value kept for reference.
-- 2.4: category_label is never blank ('Uncategorised'); stock_value_mrp is NULL, not 0, when no source holds an MRP
-- (mrp_status = 'MRP missing'), so a value total can say how many units it leaves out.
-- Current stock per location and SKU, each location counted ONCE from its system of record (BR-025).
-- Locations with no report of their own (partner consignment, employees) come from the ledger (BR-022, BR-029):
-- movements since the period start only, so those balances lack an opening figure (basis says so).
-- 2.30 (owner, 2 Dec 2026, D-080): franchise locations (FRANCHISE_ERP) take the store's own count from the franchise stores'
-- Expand (newest FRANCHISE_INVENTORY_SNAPSHOT) instead of the ledger.
-- 2.30 (owner, 2 Dec 2026): "stock value" means the warehouse only; every other stock is shown under its own category.
-- stock_category is that grouping, kept here (not in the app) so a new location type cannot slip into the wrong group
-- unnoticed: anything not named below is 'Other'.
CREATE OR REPLACE FUNCTION mart.stock_category(location_type TEXT, operated_by TEXT, location_code TEXT) RETURNS VARCHAR(40)
LANGUAGE sql IMMUTABLE AS $$
    SELECT (CASE
        WHEN location_type IN ('CENTRAL_WAREHOUSE', 'OFFLINE_WAREHOUSE', 'HEAD_OFFICE') THEN 'Warehouse'
        WHEN location_type IN ('OWN_STORE', 'POPUP_STORE') THEN 'Own stores'
        WHEN location_type = 'AMAZON_FBA' THEN 'Amazon FBA'
        WHEN location_type = 'PARTNER_CONSIGNMENT' AND (operated_by IN ('INSTAMART', 'BLINKIT', 'ZEPTO') OR location_code = 'CONSIGN_ZEPTO')
            THEN 'Quick commerce'
        WHEN location_type = 'PARTNER_CONSIGNMENT' AND operated_by = 'FRANCHISE' THEN 'Franchise stores'
        WHEN location_type = 'FRANCHISE_STORE' THEN 'Franchise stores'   -- review C (2 Dec 2026): none hold stock today
        WHEN location_type = 'PARTNER_CONSIGNMENT' AND operated_by = 'SIS' THEN 'Shoppers Stop (shop-in-shop)'
        ELSE 'Other' END)::VARCHAR(40)
$$;

CREATE OR REPLACE VIEW mart.v_stock_position_latest AS
WITH sor AS (
    SELECT l.location_key, CASE l.inventory_system_of_record WHEN 'ERP' THEN 'ERP_INVENTORY_SNAPSHOT'
           WHEN 'BLINKIT' THEN 'BLINKIT_INVENTORY' WHEN 'INSTAMART' THEN 'INSTAMART_INVENTORY'
           WHEN 'FRANCHISE_ERP' THEN 'FRANCHISE_INVENTORY_SNAPSHOT' END AS source_name
    FROM core.dim_location l WHERE l.is_stock_holding AND NOT l.is_unknown_member
      AND l.location_type NOT IN ('QC_FEEDER_WAREHOUSE', 'QC_PLATFORM_FACILITY')   -- 2.24 (owner, 30 Nov): platform stock is not ours: mart.v_platform_stock_latest
      AND l.location_type <> 'SUB_BRAND'),   -- 2.27 (owner, 1 Dec): sub-brand (DFAL) stock is kept apart: mart.v_sub_brand_stock_latest
latest AS (SELECT source_name, max(snapshot_date_key) AS snapshot_date_key FROM core.fact_inventory_snapshot GROUP BY source_name),
snap AS (
    SELECT s.location_key, s.product_key, sum(s.on_hand_qty) AS on_hand_qty, sum(coalesce(s.sellable_qty, s.on_hand_qty)) AS sellable_qty,
           sum(s.in_transit_qty) AS in_transit_qty, s.snapshot_date_key AS as_of_date_key, 'SNAPSHOT: ' || s.source_name AS basis
    FROM core.fact_inventory_snapshot s
    JOIN sor ON sor.location_key = s.location_key AND sor.source_name = s.source_name
    JOIN latest lt ON lt.source_name = s.source_name AND lt.snapshot_date_key = s.snapshot_date_key
    GROUP BY s.location_key, s.product_key, s.snapshot_date_key, s.source_name),
ledger AS (
    SELECT m.location_key, m.product_key, sum(m.quantity) AS on_hand_qty, sum(m.quantity) AS sellable_qty, NULL::NUMERIC AS in_transit_qty,
           max(m.movement_date_key) AS as_of_date_key, 'LEDGER: movements in period, no opening balance' AS basis
    FROM core.fact_stock_movement m JOIN core.dim_location l ON l.location_key = m.location_key
    WHERE l.inventory_system_of_record = 'NONE' AND l.is_stock_holding
    GROUP BY m.location_key, m.product_key HAVING sum(m.quantity) <> 0)
SELECT l.location_code, l.location_name, l.location_type, l.operated_by, l.is_sellable_stock, l.is_active,
       p.sku_code, p.product_name, p.item_type, p.lifecycle_status, p.category, p.current_mrp,
       x.on_hand_qty, x.sellable_qty, x.in_transit_qty, d.calendar_date AS as_of_date, x.basis,
       coalesce(p.category, 'Uncategorised')::VARCHAR(100) AS category_label,
       CASE WHEN p.current_mrp > 0 THEN 'MRP known' ELSE 'MRP missing' END AS mrp_status,
       CASE WHEN p.current_mrp > 0 THEN x.on_hand_qty * p.current_mrp END AS stock_value_mrp,
       p.current_cost AS unit_cost,
       CASE WHEN p.current_cost > 0 THEN x.on_hand_qty * p.current_cost END AS stock_value_cost,
       CASE WHEN p.current_cost > 0 THEN 'Cost known' ELSE 'Cost missing' END AS cost_status,
       coalesce(p.sub_category, 'Uncategorised')::VARCHAR(100) AS sub_category_label,
       mart.stock_category(l.location_type, l.operated_by, l.location_code) AS stock_category   -- 2.30
FROM (SELECT * FROM snap UNION ALL SELECT * FROM ledger) x
JOIN core.dim_location l ON l.location_key = x.location_key
JOIN core.dim_product p ON p.product_key = x.product_key
JOIN core.dim_date d ON d.date_key = x.as_of_date_key;

-- 2.27 (owner, 1 Dec 2026, D-073): stock of Ellementry's sub-brands (DFAL: sold only on Amazon, closed for now, will
-- restart). Sellable, but kept apart from Ellementry stock, so OUT of v_stock_position_latest and shown here, from the
-- latest ERP stock snapshot.
CREATE OR REPLACE VIEW mart.v_sub_brand_stock_latest AS
WITH latest AS (SELECT max(snapshot_date_key) AS snapshot_date_key FROM core.fact_inventory_snapshot
                WHERE source_name = 'ERP_INVENTORY_SNAPSHOT')
SELECT l.location_code AS sub_brand, l.location_name, l.is_sellable_stock,
       p.sku_code, p.product_name, p.item_type, p.lifecycle_status, coalesce(p.category, 'Uncategorised')::VARCHAR(100) AS category_label,
       sum(s.on_hand_qty) AS on_hand_qty, sum(coalesce(s.sellable_qty, s.on_hand_qty)) AS sellable_qty,
       p.current_cost AS unit_cost, sum(s.on_hand_qty) * nullif(p.current_cost, 0) AS stock_value_cost,
       sum(s.on_hand_qty) * nullif(p.current_mrp, 0) AS stock_value_mrp, d.calendar_date AS as_of_date
FROM core.fact_inventory_snapshot s
JOIN latest lt ON lt.snapshot_date_key = s.snapshot_date_key
JOIN core.dim_location l ON l.location_key = s.location_key AND l.location_type = 'SUB_BRAND'
JOIN core.dim_product p ON p.product_key = s.product_key
JOIN core.dim_date d ON d.date_key = s.snapshot_date_key
WHERE s.source_name = 'ERP_INVENTORY_SNAPSHOT'
GROUP BY l.location_code, l.location_name, l.is_sellable_stock, p.sku_code, p.product_name, p.item_type, p.lifecycle_status,
         p.category, p.current_cost, p.current_mrp, d.calendar_date
HAVING sum(s.on_hand_qty) <> 0;

-- 2.24 (owner, 30 Nov 2026): stock the quick-commerce platforms hold (Blinkit feeder warehouses + dark stores, Instamart
-- facilities), from their own daily reports. Kept OUT of v_stock_position_latest and the stock tiles (it is not our stock),
-- shown on its own. Items the platform lists without one of our SKUs keep the platform id (BLINKIT:<id> / INSTAMART:<id>).
CREATE OR REPLACE VIEW mart.v_platform_stock_latest AS
WITH latest AS (SELECT source_name, max(snapshot_date_key) AS snapshot_date_key FROM core.fact_inventory_snapshot
                WHERE source_name IN ('BLINKIT_INVENTORY', 'INSTAMART_INVENTORY') GROUP BY source_name)
SELECT CASE s.source_name WHEN 'BLINKIT_INVENTORY' THEN 'Blinkit' ELSE 'Instamart' END AS platform,
       l.location_code, l.location_name, l.location_type, l.city,
       CASE WHEN p.is_unknown_member THEN s.source_sku_code ELSE p.sku_code END AS sku_code,
       CASE WHEN p.is_unknown_member THEN 'Not matched to our SKU' ELSE p.product_name END AS product_name,
       p.item_type, p.lifecycle_status, coalesce(p.category, 'Uncategorised')::VARCHAR(100) AS category_label,
       sum(s.on_hand_qty) AS on_hand_qty, sum(coalesce(s.sellable_qty, s.on_hand_qty)) AS sellable_qty,
       p.current_cost AS unit_cost, sum(s.on_hand_qty) * nullif(p.current_cost, 0) AS stock_value_cost,
       sum(s.on_hand_qty) * nullif(p.current_mrp, 0) AS stock_value_mrp, d.calendar_date AS as_of_date
FROM core.fact_inventory_snapshot s
JOIN latest lt ON lt.source_name = s.source_name AND lt.snapshot_date_key = s.snapshot_date_key
JOIN core.dim_location l ON l.location_key = s.location_key
JOIN core.dim_product p ON p.product_key = s.product_key
JOIN core.dim_date d ON d.date_key = s.snapshot_date_key
GROUP BY 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 13, p.current_mrp, d.calendar_date;

-- 2.26: Amazon's own count of our FBA stock, per product, from the newest Amazon FBA inventory report (Selling Partner
-- API). Amazon's view of stock the ERP already holds at its FBA_* locations: shown beside it, never added to our stock.
CREATE OR REPLACE VIEW mart.v_amazon_fba_inventory_latest AS
WITH latest AS (SELECT max(snapshot_date_key) AS snapshot_date_key FROM core.fact_amazon_fba_inventory)
SELECT CASE WHEN p.is_unknown_member THEN a.source_sku_code ELSE p.sku_code END::VARCHAR(80) AS sku_code,
       CASE WHEN p.is_unknown_member THEN 'Not matched to our SKU' ELSE p.product_name END AS product_name,
       p.lifecycle_status, coalesce(p.category, 'Uncategorised')::VARCHAR(100) AS category_label,
       sum(a.fulfillable_qty) AS fulfillable_qty, sum(a.reserved_qty) AS reserved_qty, sum(a.unsellable_qty) AS unsellable_qty,
       sum(a.researching_qty) AS researching_qty, sum(a.inbound_qty) AS inbound_qty, sum(a.warehouse_qty) AS warehouse_qty,
       sum(a.total_qty) AS total_qty, sum(a.fulfillable_qty) * nullif(p.current_cost, 0) AS fulfillable_value_cost,
       d.calendar_date AS as_of_date
FROM core.fact_amazon_fba_inventory a
JOIN latest lt ON lt.snapshot_date_key = a.snapshot_date_key
JOIN core.dim_product p ON p.product_key = a.product_key
JOIN core.dim_date d ON d.date_key = a.snapshot_date_key
GROUP BY 1, 2, 3, 4, p.current_cost, d.calendar_date;

-- 2.26: per Amazon warehouse, Amazon's units at the end of the newest complete ledger day (the newest day in the ledger
-- is often still being filled, so the day before it is used) next to the ERP's stock at the matching FBA_<code> location.
-- Amazon's location XXXB is Seller Flex, the stock Amazon sells from our own Bagru site (its shipments equal the Amazon
-- Seller Flex sales, checked 24-28 Nov 2026): the ERP counts that stock under Bagru, so it is labelled and not compared.
CREATE OR REPLACE VIEW mart.v_amazon_fba_stock_check AS
WITH day AS (SELECT max(ledger_date_key) AS k FROM core.fact_amazon_fba_ledger
             WHERE ledger_date_key < (SELECT max(ledger_date_key) FROM core.fact_amazon_fba_ledger)),
-- Amazon codes the ERP names differently (BOM7 = FBA_THANE, HYD3 = FBA_HYD, JPX1 = FBA_JAIPUR) come through the fact's
-- location (ref.location_alias); several codes on one ERP location are listed together in fulfilment_centre.
amz AS (SELECT string_agg(DISTINCT f.fulfilment_centre, ', ') AS fulfilment_centre,
               CASE WHEN f.fulfilment_centre = 'XXXB' THEN 'SELLER_FLEX' WHEN f.location_key <> -1 THEN dl.location_code
                    ELSE 'FBA_' || f.fulfilment_centre END AS location_code,
               bool_or(f.fulfilment_centre = 'XXXB') AS is_flex,
               sum(f.ending_qty) FILTER (WHERE f.disposition = 'SELLABLE') AS amazon_sellable_qty,
               sum(f.ending_qty) FILTER (WHERE f.disposition <> 'SELLABLE') AS amazon_unsellable_qty,
               sum(f.ending_qty) AS amazon_total_qty
        FROM core.fact_amazon_fba_ledger f JOIN core.dim_location dl ON dl.location_key = f.location_key
        WHERE f.ledger_date_key = (SELECT k FROM day) GROUP BY 2),
erp AS (SELECT location_code, location_name, is_active, sum(on_hand_qty) AS erp_qty, max(as_of_date) AS erp_as_of_date
        FROM mart.v_stock_position_latest WHERE location_type = 'AMAZON_FBA' GROUP BY 1, 2, 3)
SELECT coalesce(a.location_code, e.location_code)::VARCHAR(40) AS location_code,
       coalesce(a.fulfilment_centre, substr(e.location_code, 5))::VARCHAR(20) AS fulfilment_centre, e.location_name, e.is_active,
       coalesce(a.amazon_sellable_qty, 0) AS amazon_sellable_qty, coalesce(a.amazon_unsellable_qty, 0) AS amazon_unsellable_qty,
       coalesce(a.amazon_total_qty, 0) AS amazon_total_qty,
       CASE WHEN a.is_flex THEN NULL ELSE coalesce(e.erp_qty, 0) END AS erp_qty,
       CASE WHEN a.is_flex THEN NULL ELSE coalesce(a.amazon_total_qty, 0) - coalesce(e.erp_qty, 0) END AS difference_qty,
       (SELECT calendar_date FROM core.dim_date WHERE date_key = (SELECT k FROM day)) AS amazon_as_of_date, e.erp_as_of_date,
       CASE WHEN a.is_flex THEN 'Seller Flex: our Bagru site (ERP counts it under Bagru)'
            WHEN e.location_code IS NULL THEN 'Amazon warehouse not in the ERP'
            WHEN a.location_code IS NULL THEN 'No Amazon stock reported' ELSE 'In both' END AS match_status
FROM amz a FULL JOIN erp e ON e.location_code = a.location_code;

-- Transfers sent but not yet received (OUT line with no IN line for the same document and SKU).
-- 2.4: shipments to Amazon FBA are received by Amazon, which never posts an ERP inward entry (G-007). They are split
-- out (destination_group) so "not received" at own locations stands out as the real exception.
-- 2 Dec 2026 review: a partly received transfer used to drop out completely (any inward line counted as full receipt;
-- 185 document x product lines, 391 units on 2 Dec). Now per document and product: units = sent - received, shown while
-- above 0; transfer_value is scaled to the units still missing. units_sent / units_received added at the end.
-- (Every document x product has one date, origin and destination: checked 2 Dec 2026.)
CREATE OR REPLACE VIEW mart.v_transfer_in_transit AS
WITH sent AS (
    SELECT document_number, product_key, document_date_key, from_location_key, to_location_key,
           sum(quantity) AS quantity, sum(transfer_value) AS transfer_value
    FROM core.fact_stock_transfer_line WHERE movement_direction = 'OUT'
    GROUP BY document_number, product_key, document_date_key, from_location_key, to_location_key),
received AS (
    SELECT linked_outward_document AS document_number, product_key, sum(quantity) AS quantity
    FROM core.fact_stock_transfer_line WHERE movement_direction = 'IN' AND linked_outward_document IS NOT NULL
    GROUP BY linked_outward_document, product_key),
o AS (
    SELECT s.document_number, s.product_key, s.document_date_key, s.from_location_key, s.to_location_key,
           (s.quantity - coalesce(r.quantity, 0))::NUMERIC(14, 3) AS quantity,          -- the view's column types are kept
           (s.transfer_value * (s.quantity - coalesce(r.quantity, 0)) / nullif(s.quantity, 0))::NUMERIC(14, 2) AS transfer_value,
           s.quantity AS units_sent, coalesce(r.quantity, 0) AS units_received
    FROM sent s LEFT JOIN received r ON r.document_number = s.document_number AND r.product_key = s.product_key
    WHERE s.quantity - coalesce(r.quantity, 0) > 0)
SELECT o.document_number, d.calendar_date AS sent_date,
       (SELECT period_end FROM meta.transform_run WHERE status = 'SUCCEEDED' ORDER BY transform_run_id DESC LIMIT 1) - d.calendar_date AS days_in_transit,
       fl.location_name AS from_location, tl.location_name AS to_location, tl.location_type AS to_location_type,
       p.sku_code, p.product_name, o.quantity AS units, o.transfer_value,
       CASE WHEN tl.location_type = 'AMAZON_FBA' THEN 'To Amazon FBA' ELSE 'To own locations' END AS destination_group,
       CASE WHEN (SELECT period_end FROM meta.transform_run WHERE status = 'SUCCEEDED' ORDER BY transform_run_id DESC LIMIT 1)
                 - d.calendar_date <= 60 THEN 'In transit (60 days or less)' ELSE 'Not received after 60 days' END AS transit_status,
       CASE WHEN tl.location_type = 'AMAZON_FBA' THEN 'Amazon records the receipt, not the ERP (G-007): likely received, unconfirmed'
            WHEN o.units_received > 0 THEN 'Partly received in the ERP'
            ELSE 'No inward entry in the ERP' END AS receipt_note,
       o.units_sent, o.units_received
FROM o
JOIN core.dim_date d ON d.date_key = o.document_date_key
JOIN core.dim_location fl ON fl.location_key = o.from_location_key
JOIN core.dim_location tl ON tl.location_key = o.to_location_key
JOIN core.dim_product p ON p.product_key = o.product_key;

-- 2.4: due_status says when "overdue" is measured against an assumed export date (D-094) or cannot be judged.
-- Open purchase orders, as of the PO export. document_type = the export's Document Remark; once BR-031 is
-- confirmed (po_document_remark_confirmed) return-inward documents are not purchases and are left out (BR-013).
CREATE OR REPLACE VIEW mart.v_open_purchase_orders AS
SELECT po.po_number, d.calendar_date AS po_date, dd.calendar_date AS due_date, po.as_of_date,
       po.as_of_date - d.calendar_date AS days_open,
       CASE WHEN dd.calendar_date < po.as_of_date THEN po.as_of_date - dd.calendar_date END AS days_overdue,
       pt.partner_name AS supplier, pt.partner_type AS supplier_type, p.sku_code, p.product_name, p.lifecycle_status,
       po.order_qty, po.received_qty, po.pending_qty, po.purchase_price, po.po_status, po.document_type,
       b.as_of_is_assumed, (dd.calendar_date IS NOT NULL) AS has_due_date,
       CASE WHEN dd.calendar_date IS NULL THEN 'No due date'
            WHEN dd.calendar_date >= po.as_of_date THEN 'Not yet due'
            WHEN b.as_of_is_assumed THEN 'Overdue (export date assumed)'
            ELSE 'Overdue' END AS due_status
FROM core.fact_purchase_order_line po
JOIN meta.load_batch b ON b.batch_id = po.batch_id
JOIN core.dim_date d ON d.date_key = po.po_date_key
LEFT JOIN core.dim_date dd ON dd.date_key = po.due_date_key
JOIN core.dim_partner pt ON pt.partner_key = po.partner_key
JOIN core.dim_product p ON p.product_key = po.product_key
WHERE po.po_status IN ('OPEN','IN_PROGRESS','OVERDUE') AND coalesce(po.pending_qty, 0) > 0
  AND NOT (po.document_type = 'RETURN' AND EXISTS (SELECT 1 FROM meta.pipeline_setting
           WHERE setting_key = 'po_document_remark_confirmed' AND setting_value = 'true'));

-- Supplier lead time: PO date to the receipt date the report gives. Part-delivered lines are flagged approximate (G-027).
-- Return-inward documents have no supplier lead time: left out once BR-031 is confirmed, as above.
CREATE OR REPLACE VIEW mart.v_supplier_lead_time AS
-- 2.14: from the GRN register (one row per receipt line, its own date) when it is loaded; the PO export otherwise
SELECT pt.partner_name::VARCHAR(200) AS supplier, pt.partner_type::VARCHAR(30) AS supplier_type, g.po_number::VARCHAR(60), p.sku_code::VARCHAR(40),
       p.product_name::VARCHAR(300), pd.calendar_date AS po_date, gd.calendar_date AS receipt_date,
       (gd.calendar_date - pd.calendar_date)::INTEGER AS lead_time_days, 1::SMALLINT AS receipt_count, FALSE AS is_approximate,
       g.received_qty, po.order_qty, g.document_type::VARCHAR(8)
FROM core.fact_grn_line g
JOIN core.dim_date gd ON gd.date_key = g.grn_date_key
JOIN core.dim_date pd ON pd.date_key = g.po_date_key
JOIN core.dim_partner pt ON pt.partner_key = g.partner_key
JOIN core.dim_product p ON p.product_key = g.product_key
LEFT JOIN core.fact_purchase_order_line po ON po.po_line_id = g.po_line_id
WHERE NOT (g.document_type = 'RETURN' AND EXISTS (SELECT 1 FROM meta.pipeline_setting
           WHERE setting_key = 'po_document_remark_confirmed' AND setting_value = 'true'))
UNION ALL
SELECT pt.partner_name AS supplier, pt.partner_type AS supplier_type, po.po_number, p.sku_code, p.product_name,
       d.calendar_date AS po_date, g2.calendar_date AS receipt_date, g2.calendar_date - d.calendar_date AS lead_time_days,
       g.receipt_count, (g.receipt_count > 1) AS is_approximate, g.received_qty, po.order_qty, po.document_type
FROM core.fact_goods_receipt_line g
JOIN core.fact_purchase_order_line po ON po.po_line_id = g.po_line_id
JOIN core.dim_date d ON d.date_key = po.po_date_key
JOIN core.dim_date g2 ON g2.date_key = g.grn_date_key
JOIN core.dim_partner pt ON pt.partner_key = g.partner_key
JOIN core.dim_product p ON p.product_key = g.product_key
WHERE NOT (po.document_type = 'RETURN' AND EXISTS (SELECT 1 FROM meta.pipeline_setting
           WHERE setting_key = 'po_document_remark_confirmed' AND setting_value = 'true'))
  AND NOT EXISTS (SELECT 1 FROM core.fact_grn_line);

-- Days of cover: sellable stock now / average units leaving that location per day over the last 30 days of the period
-- (sold, plus transferred out since 2.4: without transfers the central warehouse looked like years of cover)
CREATE OR REPLACE VIEW mart.v_days_of_cover AS
WITH period AS (SELECT period_end FROM meta.transform_run WHERE status = 'SUCCEEDED' ORDER BY transform_run_id DESC LIMIT 1),
sold AS (
    SELECT l.location_code, p.sku_code, sum(s.quantity) / 30.0 AS avg_daily_units
    FROM core.fact_sales_line s
    JOIN core.dim_date d ON d.date_key = s.bill_date_key
    JOIN core.dim_location l ON l.location_key = s.location_key
    JOIN core.dim_product p ON p.product_key = s.product_key
    JOIN core.dim_partner pt ON pt.partner_key = s.partner_key
    WHERE NOT pt.is_internal AND d.calendar_date > (SELECT period_end FROM period) - 30
    GROUP BY l.location_code, p.sku_code),
sent AS (      -- 2.4: stock also leaves a location by transfer (Bagru feeds the stores and FBA)
    SELECT l.location_code, p.sku_code, sum(t.quantity) / 30.0 AS avg_daily_units
    FROM core.fact_stock_transfer_line t
    JOIN core.dim_date d ON d.date_key = t.document_date_key
    JOIN core.dim_location l ON l.location_key = t.from_location_key
    JOIN core.dim_product p ON p.product_key = t.product_key
    WHERE t.movement_direction = 'OUT' AND d.calendar_date > (SELECT period_end FROM period) - 30
    GROUP BY l.location_code, p.sku_code)
SELECT sp.location_code, sp.location_name, sp.location_type, sp.sku_code, sp.product_name, sp.lifecycle_status,
       sp.sellable_qty, round(coalesce(so.avg_daily_units, 0), 3) AS avg_daily_units_30d,
       CASE WHEN coalesce(so.avg_daily_units, 0) + coalesce(se.avg_daily_units, 0) > 0
            THEN round(sp.sellable_qty / (coalesce(so.avg_daily_units, 0) + coalesce(se.avg_daily_units, 0)), 1) END AS days_of_cover,
       sp.as_of_date, sp.basis,
       round(coalesce(se.avg_daily_units, 0), 3) AS avg_daily_transfer_out_30d,
       sp.stock_value_cost, sp.category_label,
       CASE WHEN coalesce(so.avg_daily_units, 0) + coalesce(se.avg_daily_units, 0) = 0 THEN '6. Nothing sold or sent in 30 days'
            WHEN sp.sellable_qty / (coalesce(so.avg_daily_units, 0) + coalesce(se.avg_daily_units, 0)) < 30 THEN '1. Under 30 days'
            WHEN sp.sellable_qty / (coalesce(so.avg_daily_units, 0) + coalesce(se.avg_daily_units, 0)) < 90 THEN '2. 30-90 days'
            WHEN sp.sellable_qty / (coalesce(so.avg_daily_units, 0) + coalesce(se.avg_daily_units, 0)) < 180 THEN '3. 90-180 days'
            WHEN sp.sellable_qty / (coalesce(so.avg_daily_units, 0) + coalesce(se.avg_daily_units, 0)) < 365 THEN '4. 180-365 days'
            ELSE '5. Over a year' END AS cover_band
FROM mart.v_stock_position_latest sp
LEFT JOIN sold so ON so.location_code = sp.location_code AND so.sku_code = sp.sku_code
LEFT JOIN sent se ON se.location_code = sp.location_code AND se.sku_code = sp.sku_code
WHERE sp.is_sellable_stock AND sp.item_type = 'TRADING';

-- Returns by day, channel and reason
CREATE OR REPLACE VIEW mart.v_returns_daily AS
SELECT d.calendar_date, d.month_start_date, r.source_name, c.channel_name, c.sub_channel_name, pt.partner_type,
       rr.reason_name, l.location_name AS received_at, p.sku_code, p.product_name,
       sum(r.quantity) AS units_returned, sum(coalesce(r.net_return_amount, 0)) AS returns_value
FROM core.fact_return_line r
JOIN core.dim_date d ON d.date_key = r.return_date_key
JOIN core.dim_channel c ON c.channel_key = r.channel_key
JOIN core.dim_partner pt ON pt.partner_key = r.partner_key
JOIN core.dim_return_reason rr ON rr.return_reason_key = r.return_reason_key
JOIN core.dim_location l ON l.location_key = r.receiving_location_key
JOIN core.dim_product p ON p.product_key = r.product_key
WHERE NOT pt.is_internal
GROUP BY d.calendar_date, d.month_start_date, r.source_name, c.channel_name, c.sub_channel_name, pt.partner_type, rr.reason_name,
         l.location_name, p.sku_code, p.product_name;

-- Partners needing a decision: who is unclassified or classified by elimination, and how much business they carry
CREATE OR REPLACE VIEW mart.v_partner_review AS
SELECT pt.partner_name, pt.partner_role, pt.partner_type, pt.classification_method, pt.classification_rule_id, pt.is_confirmed,
       count(s.sales_line_id) AS invoice_lines, coalesce(sum(s.net_sales_amount), 0) AS net_sales,
       min(d.calendar_date) AS first_invoice, max(d.calendar_date) AS last_invoice
FROM core.dim_partner pt
LEFT JOIN core.fact_sales_line s ON s.partner_key = pt.partner_key
LEFT JOIN core.dim_date d ON d.date_key = s.bill_date_key
WHERE NOT pt.is_unknown_member AND (pt.partner_type = 'UNCLASSIFIED' OR NOT pt.is_confirmed OR pt.classification_method = 'DEFAULT_RULE' AND pt.partner_type <> 'D2C_CHANNEL_ACCOUNT')
GROUP BY pt.partner_name, pt.partner_role, pt.partner_type, pt.classification_method, pt.classification_rule_id, pt.is_confirmed;

-- What data exists for which month (so "no data" is never shown as zero)
CREATE OR REPLACE VIEW mart.v_data_coverage AS
SELECT bp.process_name, bp.build_phase, pc.period_month, pc.coverage, pc.sources, pc.notes
FROM meta.process_coverage pc JOIN meta.business_process bp USING (process_code);

-- Data-quality results of the latest successful build
CREATE OR REPLACE VIEW mart.v_data_quality_latest AS
SELECT q.check_name, q.target_table, q.severity, q.outcome, q.failed_row_count, q.details, r.finished_at
FROM meta.dq_check_result q JOIN meta.transform_run r ON r.transform_run_id = q.transform_run_id
WHERE r.transform_run_id = (SELECT max(transform_run_id) FROM meta.transform_run WHERE status = 'SUCCEEDED');

-- =============================================================================
-- 2.3 views for executive dashboards and reports
-- =============================================================================

-- Bills and orders per day: the "how many / average bill" side of sales (invoice values excl. GST, BR-001).
-- Same scope as v_net_sales_daily (internal employee stock excluded); bills = distinct invoice numbers.
CREATE OR REPLACE VIEW mart.v_sales_orders_daily AS
SELECT d.calendar_date, d.fiscal_year_label, d.fiscal_month, d.month_start_date, d.week_start_date,
       c.channel_code, c.channel_name, c.sub_channel_name, c.channel_group, l.location_code, l.location_name,
       pt.partner_type, pt.is_related_party, pt.is_sale_or_return,
       count(DISTINCT s.bill_number) AS bills,
       count(DISTINCT s.order_key) FILTER (WHERE s.order_key <> -1) AS orders,
       -- promotion units (Rs 0-3, given away) are not sold, as in v_net_sales_daily (2 Dec 2026 review)
       sum(s.quantity) FILTER (WHERE p.item_type = 'TRADING' AND NOT s.is_promotion) AS units_sold,
       sum(coalesce(s.net_sales_amount, 0)) AS invoiced_sales
FROM core.fact_sales_line s
JOIN core.dim_date d ON d.date_key = s.bill_date_key
JOIN core.dim_channel c ON c.channel_key = s.channel_key
JOIN core.dim_location l ON l.location_key = s.location_key
JOIN core.dim_partner pt ON pt.partner_key = s.partner_key
JOIN core.dim_product p ON p.product_key = s.product_key
WHERE NOT pt.is_internal
GROUP BY d.calendar_date, d.fiscal_year_label, d.fiscal_month, d.month_start_date, d.week_start_date, c.channel_code, c.channel_name,
         c.sub_channel_name, c.channel_group, l.location_code, l.location_name, pt.partner_type, pt.is_related_party, pt.is_sale_or_return;

-- Quick-commerce consumer sell-out (Blinkit, Instamart): demand, never revenue and never added to invoices (BR-024).
CREATE OR REPLACE VIEW mart.v_partner_sellout_daily AS
SELECT d.calendar_date, d.month_start_date, so.source_name, c.channel_name AS platform, so.city, l.location_name AS platform_location,
       p.sku_code, p.product_name, p.category, p.lifecycle_status,
       sum(so.units_sold) AS units_sold, sum(so.order_count) AS orders, sum(so.mrp_value) AS mrp_value,
       sum(coalesce(so.selling_value, so.gmv_reported)) AS selling_value   -- Instamart gives GMV (at MRP), no selling price
FROM core.fact_partner_sellout so
JOIN core.dim_date d ON d.date_key = so.order_date_key
JOIN core.dim_channel c ON c.channel_key = so.channel_key
JOIN core.dim_location l ON l.location_key = so.location_key
JOIN core.dim_product p ON p.product_key = so.product_key
WHERE so.source_name IN ('BLINKIT_SALES', 'INSTAMART_SALES')   -- 2.29: quick commerce only (app: quick_commerce_sell_out_daily)
GROUP BY d.calendar_date, d.month_start_date, so.source_name, c.channel_name, so.city, l.location_name, p.sku_code, p.product_name,
         p.category, p.lifecycle_status;

-- 2.29 (owner, 1 Dec 2026): franchise stores' sell-out from their own Expand: what customers bought at each store (and
-- brought back), per day, store and product. Values excl. GST. Demand at the stores, never Ellementry revenue (BR-024).
CREATE OR REPLACE VIEW mart.v_franchise_sellout_daily AS
SELECT d.calendar_date, d.month_start_date, so.platform_store_code AS store, l.location_code, l.location_name, l.is_active AS store_active,
       coalesce(pt.partner_name, 'Not mapped') AS franchise_partner,
       CASE WHEN p.is_unknown_member THEN so.source_sku_code ELSE p.sku_code END AS sku_code,
       CASE WHEN p.is_unknown_member THEN 'Not a product of ours' ELSE p.product_name END AS product_name,
       p.category, p.lifecycle_status,
       sum(so.units_sold) AS units_sold, sum(so.units_returned) AS units_returned, sum(so.units_sold - so.units_returned) AS net_units,
       sum(so.selling_value) FILTER (WHERE so.source_name = 'FRANCHISE_RETAIL_SALES') AS sales_value,
       coalesce(sum(so.selling_value) FILTER (WHERE so.source_name = 'FRANCHISE_RETAIL_RETURN'), 0) AS returns_value
FROM core.fact_partner_sellout so
JOIN core.dim_date d ON d.date_key = so.order_date_key
JOIN core.dim_location l ON l.location_key = so.location_key
JOIN core.dim_partner pt ON pt.partner_key = so.partner_key
JOIN core.dim_product p ON p.product_key = so.product_key
WHERE so.source_name IN ('FRANCHISE_RETAIL_SALES', 'FRANCHISE_RETAIL_RETURN')
GROUP BY 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11;

-- 2.29: each franchise store's own stock count (their Expand) beside the stock we rebuild for that partner from our
-- documents (sent - returned - sold). The rebuilt figure has no opening stock (D-080), so the gap is mostly stock the
-- store held before the loaded period; units sold in the last 90 days show how fast it moves.
CREATE OR REPLACE VIEW mart.v_franchise_stock_check AS
WITH snap AS (SELECT max(snapshot_date_key) AS k FROM core.fact_inventory_snapshot WHERE source_name = 'FRANCHISE_INVENTORY_SNAPSHOT'),
store AS (SELECT s.location_key, sum(s.on_hand_qty) AS store_qty, sum(s.on_hand_qty * nullif(p.current_cost, 0)) AS store_value_cost,
                 string_agg(DISTINCT s.source_location_value, ', ') AS store_name
          FROM core.fact_inventory_snapshot s JOIN snap ON s.snapshot_date_key = snap.k JOIN core.dim_product p ON p.product_key = s.product_key
          WHERE s.source_name = 'FRANCHISE_INVENTORY_SNAPSHOT' AND s.location_key <> -1 GROUP BY 1),
rebuilt AS (SELECT m.location_key, sum(m.quantity) AS rebuilt_qty FROM core.fact_stock_movement m
            JOIN core.dim_location l ON l.location_key = m.location_key AND l.location_type = 'PARTNER_CONSIGNMENT' GROUP BY 1),
sold AS (SELECT so.location_key, sum(so.units_sold - so.units_returned) FILTER (WHERE d.calendar_date > (SELECT max(calendar_date) FROM core.dim_date dd JOIN snap ON dd.date_key = snap.k) - 90) AS net_sold_90d,
                sum(so.units_sold - so.units_returned) AS net_sold_period
         FROM core.fact_partner_sellout so JOIN core.dim_date d ON d.date_key = so.order_date_key
         WHERE so.source_name IN ('FRANCHISE_RETAIL_SALES', 'FRANCHISE_RETAIL_RETURN') AND so.location_key <> -1 GROUP BY 1)
SELECT l.location_code, l.location_name, l.is_active, st.store_name, (SELECT d.calendar_date FROM core.dim_date d JOIN snap ON d.date_key = snap.k) AS as_of_date,
       coalesce(st.store_qty, 0) AS store_count_qty, st.store_value_cost, coalesce(r.rebuilt_qty, 0) AS rebuilt_qty,
       coalesce(st.store_qty, 0) - coalesce(r.rebuilt_qty, 0) AS difference_qty,
       coalesce(so.net_sold_90d, 0) AS net_sold_90d, coalesce(so.net_sold_period, 0) AS net_sold_period
FROM core.dim_location l
LEFT JOIN store st ON st.location_key = l.location_key
LEFT JOIN rebuilt r ON r.location_key = l.location_key
LEFT JOIN sold so ON so.location_key = l.location_key
WHERE l.location_type = 'PARTNER_CONSIGNMENT' AND (st.location_key IS NOT NULL OR so.location_key IS NOT NULL);

-- Order fulfilment from Bagru (WMS dispatch, BR-017): one row per outbound delivery. Durations in hours / days;
-- shipped_late = shipped after the marketplace's ship-by time (or not shipped and past it at the period end).
-- 2.4 tracking scope per channel, from the data itself: the WMS only knows what the courier reports back.
--   is_delivery_tracked: at least half the channel's shipped deliveries carry a delivery date.
--   is_rto_tracked: the channel records RTO on at least 1% of its deliveries. Marketplace returns-to-origin are handled
--   by the marketplace and never reach the WMS, so their RTO shows as zero: read rates on tracked channels only.
-- courier_group: the courier company behind the WMS spelling. weight_kg: NULL above 100 kg per delivery (data entry).
-- 2.5 sales_bill_number / sales_link_method: the ERP bill this delivery ships, found by INVOICE, ORDER or AWB (or NONE).
CREATE OR REPLACE VIEW mart.v_fulfilment AS
WITH tracking AS (
    SELECT channel_key,
           count(*) FILTER (WHERE delivery_datetime IS NOT NULL)
               >= 0.5 * nullif(count(*) FILTER (WHERE ship_datetime IS NOT NULL), 0) AS is_delivery_tracked,
           count(*) FILTER (WHERE is_rto) >= 0.01 * count(*) AS is_rto_tracked
    FROM core.fact_shipment WHERE channel_key <> -1 GROUP BY channel_key)
SELECT f.outbound_delivery_number, f.invoice_number, d.calendar_date AS order_date, d.month_start_date, d.week_start_date,
       c.channel_code, c.channel_name, c.sub_channel_name, cr.courier_name, f.payment_type, f.shipment_status, f.is_rto, f.is_on_hold,
       f.delivery_qty, f.box_count, f.destination_pincode,
       round(extract(epoch FROM f.ship_datetime - f.order_datetime) / 3600, 1) AS order_to_ship_hours,
       round(extract(epoch FROM f.delivery_datetime - f.ship_datetime) / 86400, 1) AS ship_to_deliver_days,
       CASE WHEN f.ship_by_datetime IS NULL THEN NULL
            WHEN f.ship_datetime IS NOT NULL THEN f.ship_datetime > f.ship_by_datetime
            ELSE (SELECT period_end FROM meta.transform_run WHERE status = 'SUCCEEDED' ORDER BY transform_run_id DESC LIMIT 1) > f.ship_by_datetime::DATE
       END AS shipped_late,
       f.shipment_status = 'DELIVERED' AS is_delivered,
       cr.courier_group,
       coalesce(tr.is_delivery_tracked, FALSE) AS is_delivery_tracked,
       coalesce(tr.is_rto_tracked, FALSE) AS is_rto_tracked,
       CASE WHEN f.weight_kg <= 100 THEN f.weight_kg END AS weight_kg,
       f.sales_bill_number, f.sales_link_method
FROM core.fact_shipment f
JOIN core.dim_date d ON d.date_key = f.order_date_key
JOIN core.dim_channel c ON c.channel_key = f.channel_key
JOIN core.dim_courier cr ON cr.courier_key = f.courier_key
LEFT JOIN tracking tr ON tr.channel_key = f.channel_key;

-- Stock on every saved snapshot day, each location from its own system of record (BR-025). History exists only from
-- the first saved day (BR-021, G-001): one row per day x location x SKU that was reported.
CREATE OR REPLACE VIEW mart.v_stock_position_daily AS
SELECT d.calendar_date AS snapshot_date, d.month_start_date, l.location_code, l.location_name, l.location_type, l.is_sellable_stock,
       p.sku_code, p.product_name, p.item_type, p.lifecycle_status, p.category, p.current_mrp,
       sum(s.on_hand_qty) AS on_hand_qty, sum(coalesce(s.sellable_qty, s.on_hand_qty)) AS sellable_qty, s.source_name,
       p.current_cost AS unit_cost, sum(s.on_hand_qty) * p.current_cost AS stock_value_cost,
       mart.stock_category(l.location_type, l.operated_by, l.location_code) AS stock_category   -- 2.30
FROM core.fact_inventory_snapshot s
JOIN core.dim_location l ON l.location_key = s.location_key
JOIN core.dim_product p ON p.product_key = s.product_key
JOIN core.dim_date d ON d.date_key = s.snapshot_date_key
WHERE NOT l.is_unknown_member AND l.location_type NOT IN ('QC_FEEDER_WAREHOUSE', 'QC_PLATFORM_FACILITY', 'SUB_BRAND')   -- 2.24 / 2.27: platform and sub-brand stock have their own views
  AND l.inventory_system_of_record = CASE s.source_name WHEN 'ERP_INVENTORY_SNAPSHOT' THEN 'ERP'
          WHEN 'BLINKIT_INVENTORY' THEN 'BLINKIT' WHEN 'INSTAMART_INVENTORY' THEN 'INSTAMART' END
  -- 2.30: franchise stock (FRANCHISE_ERP, D-080) stays out of the history: partner stock was never in it and the franchise
  -- count starts on 1 Dec 2026, so adding it would show a false jump. Current franchise stock: v_stock_position_latest.
GROUP BY d.calendar_date, d.month_start_date, l.location_code, l.location_name, l.location_type, l.operated_by, l.is_sellable_stock, p.sku_code,
         p.product_name, p.item_type, p.lifecycle_status, p.category, p.current_mrp, s.source_name, p.current_cost;

-- 2.32 (owner, 3 Dec 2026): stock on any recorded stock day, per stock group, for the Stock dashboard's date picker and
-- group filter. Groups: Warehouse, Own stores, Amazon FBA (ERP stock snapshot, every saved day since 31 Mar 2025),
-- Franchise stores (the franchise stores' own Expand, from 1 Dec 2026), Shoppers Stop (shop-in-shop) (our movement
-- ledger, balance up to that day, no opening balance: as in v_stock_position_latest), Blinkit and Instamart (the
-- platforms' own daily reports, as in v_platform_stock_latest: their stock, never added to our stock value).
-- The ERP's quick-commerce consignment balances (ledger) are left out: the owner takes Blinkit and Instamart from the
-- platform reports. A group with no record on a day has no rows that day (the dashboard says so; it is not zero).
-- is_latest marks each source's newest day, so the default view equals v_stock_position_latest / v_platform_stock_latest.
-- Value at cost uses today's unit cost from the ERP item master (no cost history is held).
CREATE OR REPLACE VIEW mart.v_stock_by_date AS
WITH days AS (
    SELECT DISTINCT snapshot_date_key FROM core.fact_inventory_snapshot
    WHERE source_name IN ('ERP_INVENTORY_SNAPSHOT', 'FRANCHISE_INVENTORY_SNAPSHOT', 'BLINKIT_INVENTORY', 'INSTAMART_INVENTORY')),
latest AS (SELECT source_name, max(snapshot_date_key) AS snapshot_date_key FROM core.fact_inventory_snapshot GROUP BY source_name),
snap AS (
    SELECT s.snapshot_date_key, s.location_key, s.product_key, s.source_name,
           CASE WHEN p.is_unknown_member THEN s.source_sku_code END AS platform_sku,
           sum(s.on_hand_qty) AS on_hand_qty, sum(coalesce(s.sellable_qty, s.on_hand_qty)) AS sellable_qty,
           (s.snapshot_date_key = lt.snapshot_date_key) AS is_latest
    FROM core.fact_inventory_snapshot s
    JOIN core.dim_location l ON l.location_key = s.location_key
    JOIN core.dim_product p ON p.product_key = s.product_key
    JOIN latest lt ON lt.source_name = s.source_name
    WHERE NOT l.is_unknown_member AND l.location_type <> 'SUB_BRAND'
      -- is_stock_holding (review, 3 Dec 2026): as in v_stock_position_latest, so a past day and the newest day agree
      AND ((s.source_name = 'ERP_INVENTORY_SNAPSHOT' AND l.inventory_system_of_record = 'ERP' AND l.is_stock_holding
            AND l.location_type NOT IN ('QC_FEEDER_WAREHOUSE', 'QC_PLATFORM_FACILITY'))
        OR (s.source_name = 'FRANCHISE_INVENTORY_SNAPSHOT' AND l.inventory_system_of_record = 'FRANCHISE_ERP' AND l.is_stock_holding)
        OR s.source_name IN ('BLINKIT_INVENTORY', 'INSTAMART_INVENTORY'))
    GROUP BY s.snapshot_date_key, s.location_key, s.product_key, s.source_name, 5, lt.snapshot_date_key),
ledger AS (
    SELECT dy.snapshot_date_key, m.location_key, m.product_key, 'LEDGER' AS source_name, NULL::TEXT AS platform_sku,
           sum(m.quantity) AS on_hand_qty, sum(m.quantity) AS sellable_qty,
           (dy.snapshot_date_key = (SELECT max(snapshot_date_key) FROM days)) AS is_latest
    FROM core.fact_stock_movement m
    JOIN core.dim_location l ON l.location_key = m.location_key
    JOIN days dy ON m.movement_date_key <= dy.snapshot_date_key
    WHERE l.inventory_system_of_record = 'NONE' AND l.is_stock_holding AND l.operated_by = 'SIS'
      AND l.location_type = 'PARTNER_CONSIGNMENT'
    GROUP BY dy.snapshot_date_key, m.location_key, m.product_key HAVING sum(m.quantity) <> 0)
SELECT d.calendar_date AS stock_date, x.is_latest,
       (CASE x.source_name WHEN 'BLINKIT_INVENTORY' THEN 'Blinkit' WHEN 'INSTAMART_INVENTORY' THEN 'Instamart'
            ELSE mart.stock_category(l.location_type, l.operated_by, l.location_code) END)::VARCHAR(40) AS stock_group,
       CASE x.source_name WHEN 'ERP_INVENTORY_SNAPSHOT' THEN 'Our ERP stock count'
            WHEN 'FRANCHISE_INVENTORY_SNAPSHOT' THEN 'Franchise stores'' own ERP'
            WHEN 'BLINKIT_INVENTORY' THEN 'Blinkit report' WHEN 'INSTAMART_INVENTORY' THEN 'Instamart report'
            ELSE 'Our movements (no opening balance)' END AS basis,
       l.location_code, l.location_name,
       CASE WHEN l.is_active = false THEN l.location_name || ' (closed)' ELSE l.location_name END AS location_label,
       l.location_type,
       coalesce(x.platform_sku, p.sku_code)::VARCHAR(80) AS sku_code,
       CASE WHEN x.platform_sku IS NOT NULL THEN 'Not matched to our SKU' ELSE p.product_name END AS product_name,
       p.item_type, p.lifecycle_status,
       coalesce(p.category, 'Uncategorised')::VARCHAR(100) AS category_label,
       coalesce(p.sub_category, 'Uncategorised')::VARCHAR(100) AS sub_category_label,
       x.on_hand_qty, x.sellable_qty, p.current_cost AS unit_cost,
       CASE WHEN p.current_cost > 0 THEN x.on_hand_qty * p.current_cost END AS stock_value_cost,
       CASE WHEN p.current_cost > 0 THEN 'Cost known' ELSE 'Cost missing' END AS cost_status,
       CASE WHEN p.current_mrp > 0 THEN x.on_hand_qty * p.current_mrp END AS stock_value_mrp
FROM (SELECT * FROM snap UNION ALL SELECT * FROM ledger) x
JOIN core.dim_location l ON l.location_key = x.location_key
JOIN core.dim_product p ON p.product_key = x.product_key
JOIN core.dim_date d ON d.date_key = x.snapshot_date_key;

-- Returns with the sale they reverse (where the original invoice is loaded): how long after the sale goods come back.
CREATE OR REPLACE VIEW mart.v_return_to_sale AS
SELECT r.source_name, r.return_number, d.calendar_date AS return_date, d.month_start_date, c.channel_name, c.sub_channel_name,
       p.sku_code, p.product_name, p.category, r.quantity AS units_returned, coalesce(r.net_return_amount, 0) AS returns_value,
       sd.calendar_date AS sale_date, d.calendar_date - sd.calendar_date AS days_from_sale
FROM core.fact_return_line r
JOIN core.dim_date d ON d.date_key = r.return_date_key
JOIN core.dim_channel c ON c.channel_key = r.channel_key
JOIN core.dim_product p ON p.product_key = r.product_key
JOIN core.dim_partner pt ON pt.partner_key = r.partner_key
LEFT JOIN core.fact_sales_line s ON s.sales_line_id = r.original_sales_line_id
LEFT JOIN core.dim_date sd ON sd.date_key = s.bill_date_key
WHERE NOT pt.is_internal;

-- 2.4 Every PO line of the latest export per PO (open, received, over-received), with the flags the
-- Purchasing dashboard needs: over-received (pending below zero), no due date, as-of date assumed (D-094).
CREATE OR REPLACE VIEW mart.v_purchase_order_lines AS
SELECT po.po_number, d.calendar_date AS po_date, dd.calendar_date AS due_date, po.as_of_date, b.as_of_is_assumed,
       pt.partner_name AS supplier, pt.partner_type AS supplier_type, p.sku_code, p.product_name, p.lifecycle_status,
       po.order_qty, po.received_qty, po.pending_qty, po.purchase_price, po.po_status, po.document_type,
       (po.po_status IN ('OPEN','IN_PROGRESS','OVERDUE') AND coalesce(po.pending_qty, 0) > 0) AS is_open,
       (coalesce(po.pending_qty, 0) < 0) AS is_over_received,
       CASE WHEN po.pending_qty < 0 THEN -po.pending_qty END AS over_received_qty,
       (dd.calendar_date IS NOT NULL) AS has_due_date
FROM core.fact_purchase_order_line po
JOIN meta.load_batch b ON b.batch_id = po.batch_id
JOIN core.dim_date d ON d.date_key = po.po_date_key
LEFT JOIN core.dim_date dd ON dd.date_key = po.due_date_key
JOIN core.dim_partner pt ON pt.partner_key = po.partner_key
JOIN core.dim_product p ON p.product_key = po.product_key;

-- =============================================================================
-- 2.13 views for the Discontinued & slow stock, Instamart, Days of cover and Returns dashboards
-- =============================================================================

-- Slow and dead stock: every trading SKU held at an ERP-reported location on the latest stock day, with how long since
-- the SKU last sold ANYWHERE (all channels, invoices; employee stock excluded) and how much it sold in the last 90 days.
-- in_stock_since = first saved stock day the SKU held stock at that location (31 Mar 2025 = 'at least since').
CREATE OR REPLACE VIEW mart.v_slow_stock AS
WITH period AS (SELECT period_end FROM meta.transform_run WHERE status = 'SUCCEEDED' ORDER BY transform_run_id DESC LIMIT 1),
sold AS (
    SELECT s.product_key, max(d.calendar_date) AS last_sale_date,
           sum(s.quantity) FILTER (WHERE d.calendar_date > (SELECT period_end FROM period) - 90) AS units_sold_90d,
           sum(s.quantity) FILTER (WHERE d.calendar_date > (SELECT period_end FROM period) - 365) AS units_sold_365d
    FROM core.fact_sales_line s JOIN core.dim_date d ON d.date_key = s.bill_date_key
    JOIN core.dim_partner pt ON pt.partner_key = s.partner_key
    -- a product only given away (promotion, Rs 0-3) has not sold (2 Dec 2026 review)
    WHERE NOT pt.is_internal AND s.quantity > 0 AND NOT s.is_promotion GROUP BY s.product_key),
since AS (
    SELECT s.location_key, s.product_key, min(d.calendar_date) AS in_stock_since
    FROM core.fact_inventory_snapshot s JOIN core.dim_date d ON d.date_key = s.snapshot_date_key
    WHERE s.source_name = 'ERP_INVENTORY_SNAPSHOT' AND s.on_hand_qty > 0 GROUP BY 1, 2)
SELECT sp.location_code, sp.location_name, sp.location_type, sp.sku_code, sp.product_name, sp.category_label, sp.sub_category_label,
       sp.lifecycle_status, sp.on_hand_qty, sp.stock_value_cost, sp.unit_cost, sp.as_of_date,
       so.last_sale_date, (SELECT period_end FROM period) - so.last_sale_date AS days_since_last_sale,
       coalesce(so.units_sold_90d, 0) AS units_sold_90d, coalesce(so.units_sold_365d, 0) AS units_sold_365d,
       si.in_stock_since,
       CASE WHEN so.last_sale_date IS NULL THEN '6. No sale since Apr 2025'
            WHEN (SELECT period_end FROM period) - so.last_sale_date <= 30 THEN '1. Sold in the last 30 days'
            WHEN (SELECT period_end FROM period) - so.last_sale_date <= 90 THEN '2. Last sale 31-90 days ago'
            WHEN (SELECT period_end FROM period) - so.last_sale_date <= 180 THEN '3. Last sale 91-180 days ago'
            WHEN (SELECT period_end FROM period) - so.last_sale_date <= 365 THEN '4. Last sale 181-365 days ago'
            ELSE '5. Last sale over a year ago' END AS sales_age_band
FROM mart.v_stock_position_latest sp
JOIN core.dim_location l ON l.location_code = sp.location_code
JOIN core.dim_product p ON p.sku_code = sp.sku_code
LEFT JOIN sold so ON so.product_key = p.product_key
LEFT JOIN since si ON si.location_key = l.location_key AND si.product_key = p.product_key
WHERE sp.basis LIKE 'SNAPSHOT%' AND sp.item_type = 'TRADING' AND sp.on_hand_qty > 0
  AND sp.basis <> 'SNAPSHOT: FRANCHISE_INVENTORY_SNAPSHOT';   -- 2.30: franchise stock (now a snapshot, D-080) stays out, as before

-- Stock at sale-or-return partners (Instamart, Blinkit) by month, from the ledger: sent, returned, sold through, and the
-- running balance. Movements since the period start only: there is no opening balance (G-028), so closing_qty is
-- 'stock sent and not yet sold or returned since Apr 2025', not a stock count.
-- 2.17: min_opening_qty is the least opening stock the partner must have held: for each product, how far its running
-- balance (day by day) falls below zero, added up. closing_qty_at_least = closing_qty + min_opening_qty is therefore a
-- floor for the partner's stock, never the true figure (a stock count is needed for that).
CREATE OR REPLACE VIEW mart.v_partner_stock_monthly AS
WITH daily AS (
    SELECT m.location_key, m.product_key, m.movement_date_key, sum(m.quantity) AS q
    FROM core.fact_stock_movement m
    JOIN core.dim_location l ON l.location_key = m.location_key AND l.location_type = 'PARTNER_CONSIGNMENT'
    GROUP BY 1, 2, 3),
running AS (SELECT location_key, product_key, sum(q) OVER (PARTITION BY location_key, product_key ORDER BY movement_date_key) AS bal FROM daily),
floor_ AS (SELECT location_key, sum(greatest(-lowest, 0)) AS min_opening_qty
           FROM (SELECT location_key, product_key, min(bal) AS lowest FROM running GROUP BY 1, 2) x GROUP BY 1),
mv AS (
    SELECT l.location_key, d.month_start_date, mt.movement_code, sum(m.quantity) AS q, sum(m.quantity * p.current_cost) AS v
    FROM core.fact_stock_movement m
    JOIN core.dim_location l ON l.location_key = m.location_key AND l.location_type = 'PARTNER_CONSIGNMENT'
    JOIN core.dim_movement_type mt ON mt.movement_type_key = m.movement_type_key
    JOIN core.dim_date d ON d.date_key = m.movement_date_key
    JOIN core.dim_product p ON p.product_key = m.product_key
    GROUP BY 1, 2, 3),
months AS (SELECT DISTINCT d.month_start_date FROM core.dim_date d
           WHERE d.calendar_date BETWEEN (SELECT min(period_start) FROM meta.transform_run WHERE status = 'SUCCEEDED')
                                     AND (SELECT period_end FROM meta.transform_run WHERE status = 'SUCCEEDED' ORDER BY transform_run_id DESC LIMIT 1)),
grid AS (SELECT DISTINCT mv.location_key, mo.month_start_date FROM mv CROSS JOIN months mo),
m AS (SELECT g.location_key, g.month_start_date,
             coalesce(sum(mv.q) FILTER (WHERE mv.movement_code IN ('CONSIGNMENT_IN')), 0) AS sent_qty,
             coalesce(-sum(mv.q) FILTER (WHERE mv.movement_code IN ('CONSIGNMENT_RETURN_OUT')), 0) AS returned_qty,
             coalesce(-sum(mv.q) FILTER (WHERE mv.movement_code IN ('CONSIGNMENT_SELLOUT')), 0) AS sold_qty,
             coalesce(sum(mv.q) FILTER (WHERE mv.movement_code IN ('SALE_RETURN')), 0) AS customer_returned_qty,
             coalesce(sum(mv.q), 0) AS net_qty, coalesce(sum(mv.v), 0) AS net_value_cost
      FROM grid g LEFT JOIN mv ON mv.location_key = g.location_key AND mv.month_start_date = g.month_start_date
      GROUP BY 1, 2)
SELECT m.month_start_date, l.location_code, l.location_name, l.operated_by AS partner, m.sent_qty, m.returned_qty, m.sold_qty, m.net_qty,
       sum(m.net_qty) OVER w AS closing_qty, sum(m.net_value_cost) OVER w AS closing_value_cost,
       coalesce(fl.min_opening_qty, 0) AS min_opening_qty, sum(m.net_qty) OVER w + coalesce(fl.min_opening_qty, 0) AS closing_qty_at_least,
       m.customer_returned_qty   -- B10 (2 Dec 2026): customers' returns to the partner (franchise stores); net = sent - returned - sold + this
FROM m JOIN core.dim_location l ON l.location_key = m.location_key
LEFT JOIN floor_ fl ON fl.location_key = m.location_key
WINDOW w AS (PARTITION BY m.location_key ORDER BY m.month_start_date);

-- Return reasons (Amazon FBA customer returns): units by reason and condition. reason_group / reason come from
-- ref.code_mapping (RETURN_REASON_GROUP / RETURN_REASON_LABEL); unmapped codes show as 'Other'.
CREATE OR REPLACE VIEW mart.v_return_reasons AS
SELECT d.calendar_date AS return_date, d.month_start_date, f.source_name, c.channel_name, c.sub_channel_name,
       p.sku_code, p.product_name, p.category, f.reason_code,
       coalesce(lb.standard_value, initcap(replace(lower(f.reason_code), '_', ' '))) AS reason,
       coalesce(gr.standard_value, 'Other') AS reason_group,
       initcap(replace(lower(coalesce(f.disposition, 'UNKNOWN')), '_', ' ')) AS condition_on_return,
       f.fulfilment_centre, f.quantity AS units_returned
FROM core.fact_return_reason_line f
JOIN core.dim_date d ON d.date_key = f.return_date_key
JOIN core.dim_channel c ON c.channel_key = f.channel_key
JOIN core.dim_product p ON p.product_key = f.product_key
LEFT JOIN ref.code_mapping gr ON gr.domain = 'RETURN_REASON_GROUP' AND gr.source_name = f.source_name AND gr.source_value = f.reason_code
LEFT JOIN ref.code_mapping lb ON lb.domain = 'RETURN_REASON_LABEL' AND lb.source_name = f.source_name AND lb.source_value = f.reason_code;

-- 2.19 Reorder (owner, 18 Nov 2026), replaces the 2.18 60-day rule. The warehouse supplies plain facts; the forecast, ideal stock,
-- reorder point and order quantity are worked out by the app (backend/app/services/reorder.py) from the settings the owner edits
-- on the dashboard. Scope: the Bagru warehouse only. Sales counted = all retail sales, net of returns, every channel except
-- reorder.excluded_channels (B2B orders to a business, exports via the parent company, unknown channel, Zepto; Blinkit counts like Instamart since 2.22).
-- Franchise, shop-in-shop and own-store sales are counted because that stock also leaves through the warehouse.
-- dependants first: data_quality reads inputs, inputs reads sales_monthly (a re-run failed in the old order)
-- 2.20 Expand stock status: company-wide stock per product on the newest export day (Stock Listing, all channels).
CREATE OR REPLACE VIEW mart.v_stock_status_latest AS
WITH last_day AS (SELECT max(snapshot_date_key) AS k FROM core.fact_stock_status)
SELECT p.sku_code, p.product_name, p.item_type, p.category, d.calendar_date AS as_of_date,
       f.qty_in_hand, f.usable_qty, f.unusable_qty, f.allocated_qty, f.available_to_allocate_qty,
       coalesce(f.unusable_qty, 0) + coalesce(f.allocated_qty, 0) AS blocked_qty, f.po_receivable_qty, f.average_rate, f.closing_value
FROM core.fact_stock_status f
JOIN last_day ON f.snapshot_date_key = last_day.k
JOIN core.dim_date d ON d.date_key = f.snapshot_date_key
JOIN core.dim_product p ON p.product_key = f.product_key;

-- 2.20 Expand goods in transit: issued stock not yet received, on the newest export day. Shown, never added to Bagru stock.
CREATE OR REPLACE VIEW mart.v_goods_in_transit AS
WITH last_day AS (SELECT max(snapshot_date_key) AS k FROM core.fact_goods_in_transit)
SELECT d.calendar_date AS as_of_date, f.document_number, dd.calendar_date AS document_date,
       d.calendar_date - dd.calendar_date AS days_in_transit, coalesce(f.destination_name, '(not in Issue to Channel)') AS destination_name,
       p.sku_code, p.product_name, f.source_sku_code, f.qty, f.value
FROM core.fact_goods_in_transit f
JOIN last_day ON f.snapshot_date_key = last_day.k
JOIN core.dim_date d ON d.date_key = f.snapshot_date_key
LEFT JOIN core.dim_date dd ON dd.date_key = f.document_date_key
JOIN core.dim_product p ON p.product_key = f.product_key;

DROP VIEW IF EXISTS mart.v_stock_availability;
DROP VIEW IF EXISTS mart.v_reorder_data_quality;
DROP VIEW IF EXISTS mart.v_reorder_inputs;
DROP VIEW IF EXISTS mart.v_reorder_sales_monthly;

-- Units per product and calendar month (net = sold - returned), up to the last loaded day. is_complete_month is FALSE for the
-- month the data stops in.
CREATE VIEW mart.v_reorder_sales_monthly AS
WITH st AS (
    SELECT string_to_array(replace(max(setting_value) FILTER (WHERE setting_key = 'reorder.excluded_channels'), ' ', ''), ',') AS excluded
    FROM meta.pipeline_setting),
period AS (SELECT period_end FROM meta.transform_run WHERE status = 'SUCCEEDED' ORDER BY transform_run_id DESC LIMIT 1)
SELECT s.sku_code::VARCHAR(40), s.month_start_date,
       sum(s.units_sold) AS units_sold, sum(s.units_returned) AS units_returned,
       sum(s.units_sold - s.units_returned) AS net_units,
       ((s.month_start_date + INTERVAL '1 month')::DATE - 1 <= (SELECT period_end FROM period)) AS is_complete_month,
       (SELECT period_end FROM period) AS data_through
FROM mart.v_net_sales_daily s CROSS JOIN st
WHERE s.item_type = 'TRADING' AND NOT coalesce(s.channel_code::TEXT = ANY (st.excluded), FALSE)   -- B11: no setting row = nothing excluded (was: every product 'no sales')
  AND s.sku_code IS NOT NULL
GROUP BY s.sku_code, s.month_start_date;

-- One row per product the reorder check looks at (every product the team's reorder sheet lists, plus every CONTINUED trading
-- product), with the stock components and planning fields. can_be_ordered is FALSE for discontinued and hold products: they stay
-- in the data-quality list but never get an order quantity.
CREATE VIEW mart.v_reorder_inputs AS
WITH st AS (SELECT max(setting_value) FILTER (WHERE setting_key = 'goods_receipt_location') AS warehouse FROM meta.pipeline_setting),
period AS (SELECT period_end FROM meta.transform_run WHERE status = 'SUCCEEDED' ORDER BY transform_run_id DESC LIMIT 1),
sheet AS (SELECT max(as_of_date) AS as_of_date FROM core.dim_product_planning WHERE product_key <> -1),
plan AS (SELECT DISTINCT ON (f.product_key) f.* FROM core.dim_product_planning f JOIN sheet s USING (as_of_date)
         WHERE f.product_key <> -1 ORDER BY f.product_key, f.batch_id DESC),
stock AS (
    SELECT sku_code, sum(on_hand_qty) AS warehouse_qty, max(as_of_date) AS as_of_date
    FROM mart.v_stock_position_latest WHERE location_code = (SELECT warehouse FROM st) GROUP BY sku_code),
po AS (
    SELECT sku_code, sum(pending_qty) AS open_po_qty, sum(pending_qty) FILTER (WHERE due_status LIKE 'Overdue%') AS overdue_po_qty,
           count(DISTINCT po_number) AS open_po_count, min(due_date) AS next_po_due_date, max(as_of_date) AS po_as_of
    FROM mart.v_open_purchase_orders GROUP BY sku_code),
first_sale AS (SELECT sku_code, min(month_start_date) AS first_sale_month FROM mart.v_reorder_sales_monthly WHERE net_units > 0 GROUP BY sku_code),
last_year AS (
    SELECT sku_code, sum(units_sold) AS units_12m FROM mart.v_reorder_sales_monthly
    WHERE month_start_date > (SELECT period_end FROM period) - INTERVAL '12 months' GROUP BY sku_code)
SELECT p.sku_code::VARCHAR(40), p.product_name, p.category, p.sub_category, p.material, p.lifecycle_status,
       pl.factory_name, pl.grade AS grade_in_sheet,
       CASE upper(trim(pl.grade)) WHEN 'A' THEN 'A' WHEN 'AA' THEN 'A' WHEN 'B' THEN 'B' WHEN 'C' THEN 'C' WHEN 'CC' THEN 'C' END AS grade,
       pl.list_group, (lower(coalesce(pl.list_group, '')) = 'hold') AS is_on_hold,
       (p.lifecycle_status = 'CONTINUED' AND lower(coalesce(pl.list_group, '')) <> 'hold') AS can_be_ordered,
       pl.moq, pl.mlt_days, pl.launch_date, fs.first_sale_month, p.current_cost AS unit_cost,
       coalesce(sk.warehouse_qty, 0) AS warehouse_qty,
       0::NUMERIC AS store_qty,          -- the owner counts the warehouse only (18 Nov 2026)
       0::NUMERIC AS stock_under_grn_qty,-- no source loaded as a number yet: see the plan, decision D3
       coalesce(bl.blocked_qty, 0) AS blocked_qty,  -- D4 (owner, 25 Nov 2026): unusable + allocated, company-wide (Stock Listing)
       coalesce(po.open_po_qty, 0) AS open_po_qty, coalesce(po.overdue_po_qty, 0) AS overdue_po_qty,
       coalesce(po.open_po_count, 0) AS open_po_count, po.next_po_due_date,
       coalesce(ly.units_12m, 0) AS units_sold_12m,
       sk.as_of_date AS stock_as_of, (SELECT period_end FROM period) AS data_through, (SELECT as_of_date FROM sheet) AS planning_sheet_date
FROM core.dim_product p
LEFT JOIN plan pl ON pl.product_key = p.product_key
LEFT JOIN stock sk ON sk.sku_code = p.sku_code
LEFT JOIN po ON po.sku_code = p.sku_code
LEFT JOIN mart.v_stock_status_latest bl ON bl.sku_code = p.sku_code
LEFT JOIN first_sale fs ON fs.sku_code = p.sku_code
LEFT JOIN last_year ly ON ly.sku_code = p.sku_code
WHERE p.item_type = 'TRADING' AND NOT p.is_unknown_member
  AND (p.lifecycle_status = 'CONTINUED' OR pl.product_key IS NOT NULL);

-- What the owner wants fixed or looked at before trusting the numbers.
CREATE VIEW mart.v_reorder_data_quality AS
SELECT i.sku_code, i.product_name, i.lifecycle_status, i.grade_in_sheet, i.moq, i.mlt_days, i.factory_name,
       x.issue, x.detail
FROM mart.v_reorder_inputs i
CROSS JOIN LATERAL (VALUES
  (CASE WHEN i.can_be_ordered AND i.grade IS NULL THEN 'Missing or unknown grade' END,
     CASE WHEN i.grade_in_sheet IS NULL THEN 'No grade in the sheet' ELSE 'Grade "' || i.grade_in_sheet || '" is not A, B or C' END),
  (CASE WHEN i.can_be_ordered AND i.moq IS NULL THEN 'Missing MOQ' END, 'No MOQ in the reorder sheet'),
  (CASE WHEN i.can_be_ordered AND i.moq IS NOT NULL AND i.moq <= 0 THEN 'MOQ is 0' END, 'MOQ in the reorder sheet is ' || i.moq::TEXT),
  (CASE WHEN i.can_be_ordered AND i.mlt_days IS NULL THEN 'Missing MLT' END, 'No MLT in the reorder sheet'),
  (CASE WHEN i.can_be_ordered AND i.units_sold_12m <= 0 THEN 'No sales in 12 months' END, 'No retail units sold in the last 12 months'),
  (CASE WHEN i.can_be_ordered AND i.unit_cost IS NULL THEN 'Missing cost' END, 'No unit cost: order value cannot be worked out'),
  (CASE WHEN NOT i.can_be_ordered THEN 'Excluded from ordering' END,
     CASE WHEN i.is_on_hold THEN 'On hold in the reorder sheet' ELSE 'Product is ' || lower(i.lifecycle_status) END)
) AS x(issue, detail)
WHERE x.issue IS NOT NULL
UNION ALL
SELECT o.sku_code, o.product_name, o.lifecycle_status, NULL, NULL, NULL, o.supplier,
       'Open PO past its due date', 'PO ' || o.po_number || ': ' || o.pending_qty::TEXT || ' units, ' || o.days_overdue::TEXT || ' days overdue'
FROM mart.v_open_purchase_orders o WHERE o.due_status LIKE 'Overdue%';

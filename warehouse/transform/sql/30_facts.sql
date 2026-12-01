-- =============================================================================
-- 30  Core facts, rebuilt each run from staging. Business rules are applied here.
-- Unmatched values map to the Unknown member (-1), never dropped (BR-027).
-- The prototype period (meta.pipeline_setting) is applied here (BR-020).
-- =============================================================================

DELETE FROM core.fact_stock_movement;
DELETE FROM core.bridge_return_goods_receipt;
DELETE FROM core.bridge_shipment_sku;
DELETE FROM core.fact_shipment;
DELETE FROM core.fact_return_line;
DELETE FROM core.bridge_goods_receipt_grn;
DELETE FROM core.fact_goods_receipt_line;
DELETE FROM core.fact_purchase_order_line;
DELETE FROM core.fact_sales_line;
DELETE FROM core.fact_stock_transfer_line;
DELETE FROM core.fact_return_reason_line;
DELETE FROM core.fact_erp_document_movement;
DELETE FROM core.dim_product_planning;
DELETE FROM core.fact_grn_line;
DELETE FROM core.fact_partner_sellout;
DELETE FROM core.fact_inventory_snapshot;
DELETE FROM core.fact_stock_status;
DELETE FROM core.fact_goods_in_transit;
DELETE FROM core.fact_amazon_fba_inventory;
DELETE FROM core.fact_amazon_fba_ledger;

-- lookups: every mapping resolved to a dimension key once
CREATE TEMP TABLE lk_loc ON COMMIT DROP AS
SELECT a.source_name, a.source_field, a.source_value, d.location_key
FROM ref.location_alias a JOIN core.dim_location d ON d.location_code = a.location_code;
CREATE TEMP TABLE lk_chan ON COMMIT DROP AS
SELECT a.source_name, a.source_field, a.source_value, d.channel_key
FROM ref.channel_alias a JOIN core.dim_channel d ON d.channel_code = a.channel_code;
CREATE TEMP TABLE lk_prefix ON COMMIT DROP AS
SELECT a.source_name, a.doc_prefix, d.location_key
FROM ref.document_prefix_location a JOIN core.dim_location d ON d.location_code = a.location_code;

-- --------------------------------------------------------------------- sales lines
INSERT INTO core.fact_sales_line (source_name, bill_number, bill_fy_start, source_sku_code, line_occurrence, bill_date_key, bill_datetime,
    order_key, product_key, location_key, channel_key, partner_key, payment_mode_raw, ship_to_pincode, ship_to_city,
    ship_to_state_code, quantity, unit_rate, unit_mrp, gross_amount, discount_amount, net_sales_amount, net_amount_method,
    tax_amount, line_total_amount, unit_cost, batch_id, source_row_number)
SELECT 'ERP_RETAIL_SALES', s.bill_number, s.bill_fy_start, s.source_sku_code, s.line_occurrence, stg.date_key(s.bill_date), s.bill_datetime,
       coalesce(o.order_key, -1), coalesce(p.product_key, -1), coalesce(l.location_key, -1), coalesce(c.channel_key, -1),
       coalesce(pt.partner_key, -1), s.payment_mode_raw, s.ship_to_pincode, s.ship_to_city, s.ship_to_state_code,
       s.quantity, s.unit_rate, s.unit_mrp, s.gross_amount, s.discount_amount, n.net, n.method,
       s.tax_amount, s.assessable_value, s.unit_cost, s.batch_id, s.source_row_number
FROM stg.retail_sales s
CROSS JOIN LATERAL (SELECT CASE WHEN s.doc_value >= 0 THEN s.doc_value                                   -- BR-002
                                WHEN s.doc_value IS NULL AND s.assessable_value - s.tax_amount >= 0 THEN s.assessable_value - s.tax_amount END AS net,
                           CASE WHEN s.doc_value >= 0 THEN 'SOURCE'
                                WHEN s.doc_value IS NULL AND s.assessable_value - s.tax_amount >= 0 THEN 'DERIVED' ELSE 'MISSING' END AS method) n
LEFT JOIN core.dim_product p ON p.sku_code = s.sku_code
LEFT JOIN lk_loc l ON l.source_name = 'ERP_RETAIL_SALES' AND l.source_field = 'CHANNELNAME' AND l.source_value = s.location_value
LEFT JOIN lk_chan c ON c.source_name = 'ERP_RETAIL_SALES' AND c.source_field = 'CONTACTNAME' AND c.source_value = s.contact_name   -- BR-006
LEFT JOIN core.dim_partner pt ON pt.partner_name = s.contact_name AND pt.partner_role = 'CUSTOMER'
LEFT JOIN core.dim_order o ON o.channel_key = coalesce(c.channel_key, -1) AND o.external_order_number = s.order_number
WHERE s.bill_date BETWEEN (SELECT period_start FROM ctx) AND (SELECT period_end FROM ctx) AND s.quantity > 0;

INSERT INTO core.fact_sales_line (source_name, bill_number, bill_fy_start, source_sku_code, line_occurrence, bill_date_key, bill_datetime,
    order_key, product_key, location_key, channel_key, partner_key, ship_to_pincode, ship_to_city,
    quantity, unit_rate, unit_mrp, gross_amount, discount_amount, net_sales_amount, net_amount_method,
    tax_amount, line_total_amount, batch_id, source_row_number)
SELECT 'ERP_DOMESTIC_SALES', s.bill_number, s.bill_fy_start, s.source_sku_code, s.line_occurrence, stg.date_key(s.bill_date), s.bill_datetime,
       -1, coalesce(p.product_key, -1), coalesce(l.location_key, -1), coalesce(pt.default_channel_key, -1), coalesce(pt.partner_key, -1),
       s.ship_to_pincode, s.ship_to_city, s.quantity, s.unit_rate, s.unit_mrp, s.gross_amount, s.discount_amount, n.net, n.method,
       s.tax_amount, s.net_amount, s.batch_id, s.source_row_number
FROM stg.domestic_sales s
CROSS JOIN LATERAL (SELECT CASE WHEN s.taxable >= 0 THEN s.taxable                                         -- BR-003
                                WHEN s.taxable IS NULL AND s.net_amount - s.tax_amount >= 0 THEN s.net_amount - s.tax_amount END AS net,
                           CASE WHEN s.taxable >= 0 THEN 'SOURCE'
                                WHEN s.taxable IS NULL AND s.net_amount - s.tax_amount >= 0 THEN 'DERIVED' ELSE 'MISSING' END AS method) n
LEFT JOIN core.dim_product p ON p.sku_code = s.sku_code
LEFT JOIN lk_loc l ON l.source_name = 'ERP_DOMESTIC_SALES' AND l.source_field = 'CHANNELNAME' AND l.source_value = s.location_value
LEFT JOIN core.dim_partner pt ON pt.partner_name = s.contact_name AND pt.partner_role = 'CUSTOMER'          -- channel via partner (BR-010)
WHERE s.bill_date BETWEEN (SELECT period_start FROM ctx) AND (SELECT period_end FROM ctx) AND s.quantity > 0;

-- sales promotion (owner, 27 Nov 2026; D-023): trading items billed at Rs 0-3 a unit are given away, not sold
-- Not for the customers in promotion_exclude_partners (Sundry Customer: billed at Rs 1 to hold stock for a real order).
UPDATE core.fact_sales_line s SET is_promotion = TRUE
FROM core.dim_product p, core.dim_partner pt
WHERE p.product_key = s.product_key AND p.item_type = 'TRADING' AND pt.partner_key = s.partner_key
  AND s.unit_rate <= (SELECT setting_value::NUMERIC FROM meta.pipeline_setting WHERE setting_key = 'promotion_max_unit_rate')
  AND NOT (pt.partner_name = ANY (SELECT btrim(x) FROM meta.pipeline_setting,
                                         unnest(string_to_array(setting_value, ',')) x WHERE setting_key = 'promotion_exclude_partners'));

-- --------------------------------------------------------------------- returns
INSERT INTO core.fact_return_line (source_name, return_number, source_sku_code, line_occurrence, return_date_key,
    first_receipt_date_key, last_receipt_date_key, original_bill_number, order_key, product_key, receiving_location_key,
    channel_key, partner_key, return_reason_key, quantity, unit_rate, discount_amount, net_return_amount, net_amount_method,
    tax_amount, batch_id, source_row_number)
SELECT 'ERP_RETAIL_RETURN', s.return_number, s.source_sku_code, s.line_occurrence, stg.date_key(s.return_date),
       stg.date_key(s.return_date), stg.date_key(s.return_date), s.original_bill_number,
       coalesce(o.order_key, -1), coalesce(p.product_key, -1), coalesce(l.location_key, -1), coalesce(c.channel_key, -1),
       coalesce(pt.partner_key, -1), -1, s.quantity, s.unit_rate, s.discount_amount, n.net, n.method, s.tax_amount,
       s.batch_id, s.source_row_number
FROM stg.retail_return s
CROSS JOIN LATERAL (SELECT CASE WHEN s.doc_value >= 0 THEN s.doc_value
                                WHEN s.doc_value IS NULL AND s.assessable_value - s.tax_amount >= 0 THEN s.assessable_value - s.tax_amount END AS net,
                           CASE WHEN s.doc_value >= 0 THEN 'SOURCE'
                                WHEN s.doc_value IS NULL AND s.assessable_value - s.tax_amount >= 0 THEN 'DERIVED' ELSE 'MISSING' END AS method) n
LEFT JOIN core.dim_product p ON p.sku_code = s.sku_code
LEFT JOIN lk_loc l ON l.source_name = 'ERP_RETAIL_RETURN' AND l.source_field = 'CONTACTNAME' AND l.source_value = s.contact_name   -- BR-009
LEFT JOIN lk_chan c ON c.source_name = 'ERP_RETAIL_RETURN' AND c.source_field = 'CONTACTNAME' AND c.source_value = s.contact_name
LEFT JOIN core.dim_partner pt ON pt.partner_name = s.contact_name AND pt.partner_role = 'CUSTOMER'
LEFT JOIN core.dim_order o ON o.channel_key = coalesce(c.channel_key, -1) AND o.external_order_number = s.order_number
WHERE s.return_date BETWEEN (SELECT period_start FROM ctx) AND (SELECT period_end FROM ctx) AND s.quantity > 0;

INSERT INTO core.fact_return_line (source_name, return_number, source_sku_code, line_occurrence, return_date_key,
    first_receipt_date_key, last_receipt_date_key, original_bill_number, order_key, product_key, receiving_location_key,
    channel_key, partner_key, return_reason_key, quantity, unit_rate, discount_amount, net_return_amount, net_amount_method,
    tax_amount, batch_id, source_row_number)
SELECT 'ERP_DOMESTIC_RETURN', s.return_number, s.source_sku_code, s.line_occurrence, stg.date_key(s.return_date),   -- credit-note date (BR-023)
       stg.date_key(rc.first_d), stg.date_key(rc.last_d), s.original_bill_number,
       -1, coalesce(p.product_key, -1), coalesce(l.location_key, -1), coalesce(pt.default_channel_key, -1),
       coalesce(pt.partner_key, -1), -1, s.quantity, s.unit_rate, s.discount_amount, n.net, n.method, s.tax_amount,
       s.batch_id, s.source_row_number
FROM stg.domestic_return s
CROSS JOIN LATERAL (SELECT CASE WHEN s.doc_value >= 0 THEN s.doc_value
                                WHEN s.doc_value IS NULL AND s.assessable_value - s.tax_amount >= 0 THEN s.assessable_value - s.tax_amount END AS net,
                           CASE WHEN s.doc_value >= 0 THEN 'SOURCE'
                                WHEN s.doc_value IS NULL AND s.assessable_value - s.tax_amount >= 0 THEN 'DERIVED' ELSE 'MISSING' END AS method) n
LEFT JOIN (SELECT batch_id, source_row_number, min(goods_receipt_date) first_d, max(goods_receipt_date) last_d
           FROM stg.domestic_return_receipt GROUP BY 1, 2) rc ON rc.batch_id = s.batch_id AND rc.source_row_number = s.source_row_number
LEFT JOIN core.dim_product p ON p.sku_code = s.sku_code
LEFT JOIN lk_loc l ON l.source_name = 'ERP_DOMESTIC_RETURN' AND l.source_field = 'CHANNELNAME' AND l.source_value = s.location_value
LEFT JOIN core.dim_partner pt ON pt.partner_name = s.contact_name AND pt.partner_role = 'CUSTOMER'
WHERE s.return_date BETWEEN (SELECT period_start FROM ctx) AND (SELECT period_end FROM ctx) AND s.quantity > 0;

INSERT INTO core.bridge_return_goods_receipt (return_line_id, receipt_seq, goods_receipt_number, goods_receipt_date)
SELECT f.return_line_id, r.receipt_seq, r.goods_receipt_number, r.goods_receipt_date
FROM stg.domestic_return_receipt r
JOIN core.fact_return_line f ON f.source_name = 'ERP_DOMESTIC_RETURN' AND f.batch_id = r.batch_id AND f.source_row_number = r.source_row_number
WHERE r.goods_receipt_date IS NOT NULL;

-- link each return to the invoice line it reverses (same bill, same product). Bill numbers restart every financial
-- year, so the bill is the latest one of that number dated on or before the return.
UPDATE core.fact_return_line r SET original_sales_line_id = m.sales_line_id
FROM (SELECT DISTINCT ON (x.return_line_id) x.return_line_id, s.sales_line_id
      FROM core.fact_return_line x
      JOIN core.fact_sales_line s ON s.bill_number = x.original_bill_number AND s.product_key = x.product_key
      WHERE s.product_key <> -1
      ORDER BY x.return_line_id, (s.bill_date_key <= x.return_date_key) DESC, s.bill_date_key DESC, s.line_occurrence) m
WHERE m.return_line_id = r.return_line_id;

-- --------------------------------------------------------------------- stock transfers
-- OUT: sender from the document prefix (until the ERP export carries a location), receiver from CONTACTNAME.
-- Lines staged from Issue / Receipt from Channel (26 Nov 2026) keep the transfer source names here (check constraint
-- ck_transfer_direction_source); their batch_id shows the report they came from.
INSERT INTO core.fact_stock_transfer_line (source_name, document_number, source_sku_code, line_occurrence, movement_direction,
    document_date_key, from_location_key, to_location_key, product_key, quantity, unit_rate, transfer_value, document_status,
    batch_id, source_row_number)
SELECT 'ERP_STOCK_TRANSFER_OUT', s.document_number, s.source_sku_code, s.line_occurrence, 'OUT', stg.date_key(s.document_date),
       coalesce(f.location_key, -1), coalesce(t.location_key, -1), coalesce(p.product_key, -1), s.quantity, s.unit_rate,
       s.transfer_value, s.document_status, s.batch_id, s.source_row_number
FROM stg.transfer_out s
LEFT JOIN lk_prefix f ON f.source_name = 'ERP_STOCK_TRANSFER_OUT' AND f.doc_prefix = s.doc_prefix
LEFT JOIN lk_loc t ON t.source_name = 'ERP_STOCK_TRANSFER_OUT' AND t.source_field = 'CONTACTNAME' AND t.source_value = s.contact_name
LEFT JOIN core.dim_product p ON p.sku_code = s.sku_code
WHERE s.document_date BETWEEN (SELECT period_start FROM ctx) AND (SELECT period_end FROM ctx) AND s.quantity > 0
  AND NOT (coalesce(f.location_key, -1) = coalesce(t.location_key, -1) AND coalesce(f.location_key, -1) <> -1);

-- IN: sender from CONTACTNAME, receiver = receiver of the linked outward document (the inward prefix is ambiguous)
INSERT INTO core.fact_stock_transfer_line (source_name, document_number, source_sku_code, line_occurrence, movement_direction,
    document_date_key, linked_outward_document, from_location_key, to_location_key, product_key, quantity, unit_rate,
    transfer_value, document_status, batch_id, source_row_number)
SELECT 'ERP_STOCK_TRANSFER_IN', s.document_number, s.source_sku_code, s.line_occurrence, 'IN', stg.date_key(s.document_date),
       s.linked_outward_document, coalesce(f.location_key, -1), coalesce(od.to_key, -1), coalesce(p.product_key, -1),
       s.quantity, s.unit_rate, s.transfer_value, s.document_status, s.batch_id, s.source_row_number
FROM stg.transfer_in s
LEFT JOIN lk_loc f ON f.source_name = 'ERP_STOCK_TRANSFER_IN' AND f.source_field = 'CONTACTNAME' AND f.source_value = s.contact_name
LEFT JOIN (SELECT o.document_number, min(t.location_key) to_key FROM stg.transfer_out o
           JOIN lk_loc t ON t.source_name = 'ERP_STOCK_TRANSFER_OUT' AND t.source_field = 'CONTACTNAME' AND t.source_value = o.contact_name
           GROUP BY o.document_number) od ON od.document_number = s.linked_outward_document
LEFT JOIN core.dim_product p ON p.sku_code = s.sku_code
WHERE s.document_date BETWEEN (SELECT period_start FROM ctx) AND (SELECT period_end FROM ctx) AND s.quantity > 0
  AND NOT (coalesce(f.location_key, -1) = coalesce(od.to_key, -1) AND coalesce(f.location_key, -1) <> -1);

-- --------------------------------------------------------------------- purchase orders and goods receipts
INSERT INTO core.fact_purchase_order_line (po_number, source_sku_code, line_occurrence, po_date_key, due_date_key, partner_key,
    product_key, order_qty, received_qty, returned_to_supplier_qty, pending_qty, purchase_price, purchase_amount, po_status,
    po_status_raw, as_of_date, document_type, batch_id, source_row_number)
SELECT s.po_number, s.source_sku_code, s.line_occurrence, stg.date_key(s.po_date), stg.date_key(s.due_date),
       coalesce(pt.partner_key, -1), coalesce(p.product_key, -1), s.order_qty, s.received_qty, s.returned_qty, s.pending_qty,
       s.purchase_price, s.purchase_amount, coalesce(st.standard_value, 'UNMAPPED'), coalesce(s.po_status_raw, ''), s.as_of_date,
       s.document_type, s.batch_id, s.source_row_number
FROM stg.purchase_order s
LEFT JOIN core.dim_partner pt ON pt.partner_name = s.contact_name AND pt.partner_role = 'SUPPLIER'
LEFT JOIN core.dim_product p ON p.sku_code = s.sku_code
LEFT JOIN ref.code_mapping st ON st.domain = 'PO_STATUS' AND st.source_name = 'ERP_PURCHASE_ORDER' AND st.source_value = s.po_status_raw
WHERE s.po_date BETWEEN (SELECT period_start FROM ctx) AND (SELECT period_end FROM ctx) AND s.order_qty > 0;

-- One receipt row per PO line as the report states it: quantity received to date and the ONE date given.
-- A part-delivered line lists several receipt numbers in one cell; they go to the bridge, without split quantities.
INSERT INTO core.fact_goods_receipt_line (po_line_id, po_number, source_sku_code, line_occurrence, grn_date_key, receipt_count,
    partner_key, product_key, receiving_location_key, received_qty, batch_id, source_row_number)
SELECT po.po_line_id, s.po_number, s.source_sku_code, s.line_occurrence, stg.date_key(s.grn_date),
       greatest(cardinality(array_remove(string_to_array(s.grn_number, ';'), '')), 1),
       po.partner_key, po.product_key,
       coalesce((SELECT dl.location_key FROM core.dim_location dl JOIN meta.pipeline_setting ps     -- all receipts arrive at
                 ON ps.setting_key = 'goods_receipt_location' AND dl.location_code = ps.setting_value), -1),  -- Bagru (BR-032)
       s.received_qty, s.batch_id, s.source_row_number
FROM stg.purchase_order s
JOIN core.fact_purchase_order_line po ON po.po_number = s.po_number AND po.source_sku_code = s.source_sku_code
                                     AND po.line_occurrence = s.line_occurrence
WHERE s.grn_number IS NOT NULL AND s.received_qty > 0
  AND s.grn_date BETWEEN (SELECT period_start FROM ctx) AND (SELECT period_end FROM ctx);

INSERT INTO core.bridge_goods_receipt_grn (receipt_line_id, grn_seq, grn_number)
SELECT g.receipt_line_id, u.seq, btrim(u.grn)
FROM core.fact_goods_receipt_line g
JOIN stg.purchase_order s ON s.batch_id = g.batch_id AND s.source_row_number = g.source_row_number
CROSS JOIN LATERAL unnest(string_to_array(s.grn_number, ';')) WITH ORDINALITY AS u(grn, seq)
WHERE btrim(u.grn) <> '';

-- --------------------------------------------------------------------- platform sell-out (demand, not revenue: BR-024)
INSERT INTO core.fact_partner_sellout (source_name, order_date_key, platform_store_code, source_sku_code, channel_key, partner_key,
    location_key, product_key, city, units_sold, order_count, mrp_value, selling_value, batch_id)
SELECT 'BLINKIT_SALES', stg.date_key(s.order_date), coalesce(s.supply_city, 'UNKNOWN'), coalesce(s.source_sku_code, '#NO_SKU'),
       coalesce((SELECT channel_key FROM lk_chan WHERE source_name = 'BLINKIT_SALES' AND source_value = '*'), -1),
       coalesce((SELECT dp.partner_key FROM ref.code_mapping m JOIN core.dim_partner dp ON dp.partner_name = m.standard_value AND dp.partner_role = 'CUSTOMER'
                 WHERE m.domain = 'PLATFORM_PARTNER' AND m.source_name = 'BLINKIT_SALES'), -1),
       -1,                                            -- which Blinkit location the units left is not in the export
       coalesce(p.product_key, -1), coalesce(s.supply_city, 'UNKNOWN'),
       sum(s.quantity), count(DISTINCT s.order_id), sum(s.quantity * s.unit_mrp), sum(s.selling_value), max(s.batch_id)
FROM stg.blinkit_sales s LEFT JOIN core.dim_product p ON p.sku_code = s.sku_code
WHERE s.order_status = 'DELIVERED'                                                                         -- BR-018
  AND s.order_date BETWEEN (SELECT period_start FROM ctx) AND (SELECT period_end FROM ctx)
GROUP BY s.order_date, s.supply_city, coalesce(s.source_sku_code, '#NO_SKU'), p.product_key;   -- no SKU: kept, Unknown product (BR-027)

INSERT INTO core.fact_partner_sellout (source_name, order_date_key, platform_store_code, source_sku_code, channel_key, partner_key,
    location_key, product_key, city, units_sold, combo_units_sold, mrp_value, gmv_reported, batch_id)
SELECT 'INSTAMART_SALES', stg.date_key(s.order_date), s.store_id, coalesce(s.source_sku_code, '#NO_SKU'),
       coalesce((SELECT channel_key FROM lk_chan WHERE source_name = 'INSTAMART_SALES' AND source_value = '*'), -1),
       -1, -1, coalesce(p.product_key, -1), coalesce(max(s.city), 'UNKNOWN'),
       sum(s.units_sold), sum(s.combo_units_sold), sum(s.units_sold * s.unit_mrp), sum(s.gmv), max(s.batch_id)
FROM stg.instamart_sales s LEFT JOIN core.dim_product p ON p.sku_code = s.sku_code
WHERE s.order_date BETWEEN (SELECT period_start FROM ctx) AND (SELECT period_end FROM ctx) AND s.store_id IS NOT NULL
GROUP BY s.order_date, s.store_id, coalesce(s.source_sku_code, '#NO_SKU'), p.product_key;

-- 2.29 (owner, 1 Dec 2026): franchise sell-out from the stores' own Expand. Store -> our franchise partner's consignment
-- location (ref.location_alias, by the store status sheet's addresses); the partner is that location's partner.
-- Values excl. GST (BR-002). Non-product lines (Packing, SHIPPING R, GIFT) keep their code as an unknown product (BR-027).
INSERT INTO core.fact_partner_sellout (source_name, order_date_key, platform_store_code, source_sku_code, channel_key, partner_key,
    location_key, product_key, city, units_sold, units_returned, mrp_value, selling_value, batch_id)
SELECT 'FRANCHISE_RETAIL_SALES', stg.date_key(s.bill_date), s.store, coalesce(s.source_sku_code, '#NO_SKU'),
       coalesce((SELECT channel_key FROM core.dim_channel WHERE channel_code = 'FRANCHISE'), -1),
       coalesce(max(dl.partner_key), -1), coalesce(max(l.location_key), -1), coalesce(p.product_key, -1), 'UNKNOWN',
       sum(s.quantity), 0, greatest(sum(s.quantity * coalesce(s.unit_mrp, 0)), 0), greatest(sum(s.doc_value), 0), max(s.batch_id)
FROM stg.franchise_retail_sales s
LEFT JOIN lk_loc l ON l.source_name = 'FRANCHISE_RETAIL_SALES' AND l.source_field = 'CHANNELNAME' AND l.source_value = s.store
LEFT JOIN core.dim_location dl ON dl.location_key = l.location_key
LEFT JOIN core.dim_product p ON p.sku_code = s.sku_code
WHERE s.bill_date BETWEEN (SELECT period_start FROM ctx) AND (SELECT period_end FROM ctx) AND s.quantity > 0
GROUP BY s.bill_date, s.store, coalesce(s.source_sku_code, '#NO_SKU'), p.product_key;

INSERT INTO core.fact_partner_sellout (source_name, order_date_key, platform_store_code, source_sku_code, channel_key, partner_key,
    location_key, product_key, city, units_sold, units_returned, mrp_value, selling_value, batch_id)
SELECT 'FRANCHISE_RETAIL_RETURN', stg.date_key(s.return_date), coalesce(s.store, 'UNKNOWN (bill before the loaded period)'),
       coalesce(s.source_sku_code, '#NO_SKU'),
       coalesce((SELECT channel_key FROM core.dim_channel WHERE channel_code = 'FRANCHISE'), -1),
       coalesce(max(dl.partner_key), -1), coalesce(max(l.location_key), -1), coalesce(p.product_key, -1), 'UNKNOWN',
       0, sum(s.quantity), NULL, greatest(sum(s.doc_value), 0), max(s.batch_id)
FROM stg.franchise_retail_return s
LEFT JOIN lk_loc l ON l.source_name = 'FRANCHISE_RETAIL_RETURN' AND l.source_field = 'CHANNELNAME' AND l.source_value = s.store
LEFT JOIN core.dim_location dl ON dl.location_key = l.location_key
LEFT JOIN core.dim_product p ON p.sku_code = s.sku_code
WHERE s.return_date BETWEEN (SELECT period_start FROM ctx) AND (SELECT period_end FROM ctx) AND s.quantity > 0
GROUP BY s.return_date, coalesce(s.store, 'UNKNOWN (bill before the loaded period)'), coalesce(s.source_sku_code, '#NO_SKU'), p.product_key;

-- --------------------------------------------------------------------- stock snapshots (non-zero rows only)
INSERT INTO core.fact_inventory_snapshot (source_name, snapshot_date_key, source_location_value, source_sku_code, location_key,
    product_key, on_hand_qty, sellable_qty, unsellable_qty, in_transit_qty, incoming_qty, damaged_qty, lost_qty, expired_qty,
    recalled_qty, platform_net_scheduled_qty, unit_mrp, batch_id)
SELECT s.source_name, stg.date_key(s.snapshot_date), s.location_value, s.source_sku_code, coalesce(l.location_key, -1),
       coalesce(p.product_key, -1), s.on_hand_qty, s.sellable_qty, s.unsellable_qty, s.in_transit_qty, s.incoming_qty,
       s.damaged_qty, s.lost_qty, s.expired_qty, s.recalled_qty, s.net_scheduled_qty,
       CASE WHEN s.unit_mrp >= 0 THEN s.unit_mrp END, s.batch_id
FROM stg.inventory_snapshot s
LEFT JOIN lk_loc l ON l.source_name = s.source_name AND l.source_value = s.location_value
                  AND l.source_field = CASE s.source_name WHEN 'ERP_INVENTORY_SNAPSHOT' THEN 'location column header'
                                                          WHEN 'FRANCHISE_INVENTORY_SNAPSHOT' THEN 'location column header'
                                                          WHEN 'BLINKIT_INVENTORY' THEN 'Warehouse Facility Name' ELSE 'FacilityName' END
LEFT JOIN core.dim_product p ON p.sku_code = s.sku_code
WHERE s.snapshot_date BETWEEN (SELECT period_start FROM ctx) - 1 AND (SELECT period_end FROM ctx) + 1   -- the day before = opening stock (BR-033)
  AND s.on_hand_qty IS NOT NULL
  AND (s.on_hand_qty <> 0 OR coalesce(s.in_transit_qty, 0) <> 0 OR coalesce(s.incoming_qty, 0) <> 0);

-- --------------------------------------------------------------------- Expand stock status and goods in transit (2.20)
-- Company-wide stock per product (Stock Listing) and issued stock not yet received (Goods InTransit), per export day.
-- Same days as the stock snapshots: the day before the period (opening) to the morning after its end (BR-033, 2.20).
INSERT INTO core.fact_stock_status (snapshot_date_key, product_key, source_sku_code, qty_in_hand, usable_qty, unusable_qty,
    allocated_qty, available_to_allocate_qty, po_receivable_qty, average_rate, closing_value, batch_id, source_row_number)
SELECT stg.date_key(s.snapshot_date), coalesce(p.product_key, -1), s.source_sku_code, s.qty_in_hand, s.usable_qty, s.unusable_qty,
       s.allocated_qty, s.available_to_allocate_qty, s.po_receivable_qty, s.average_rate, s.closing_value, s.batch_id, s.source_row_number
FROM stg.stock_status s LEFT JOIN core.dim_product p ON p.sku_code = s.sku_code
WHERE s.snapshot_date BETWEEN (SELECT period_start FROM ctx) - 1 AND (SELECT period_end FROM ctx) + 1
  AND (coalesce(s.qty_in_hand, 0) <> 0 OR coalesce(s.usable_qty, 0) <> 0 OR coalesce(s.unusable_qty, 0) <> 0
       OR coalesce(s.allocated_qty, 0) <> 0 OR coalesce(s.po_receivable_qty, 0) <> 0);

INSERT INTO core.fact_goods_in_transit (snapshot_date_key, document_number, document_date_key, destination_name, product_key,
    source_sku_code, qty, value, batch_id, source_row_number)
SELECT stg.date_key(g.snapshot_date), g.document_number, stg.date_key(g.document_date), g.destination_name, coalesce(p.product_key, -1),
       coalesce(g.source_sku_code, '#NO_SKU'), g.qty, g.value, g.batch_id, g.source_row_number
FROM stg.goods_in_transit g LEFT JOIN core.dim_product p ON p.sku_code = g.sku_code
WHERE g.snapshot_date BETWEEN (SELECT period_start FROM ctx) - 1 AND (SELECT period_end FROM ctx) + 1 AND coalesce(g.qty, 0) <> 0;

-- Amazon's own count of the FBA stock (2.26): never added to our stock (the ERP holds it at its FBA_* locations). Listing
-- SKUs without a match go to the Unknown product (-1) with the SKU kept. An Amazon warehouse is the ERP location named in
-- ref.location_alias (AMAZON_FBA_LEDGER / Location: BOM7 = FBA_THANE, HYD3 = FBA_HYD, JPX1 = FBA_JAIPUR), else FBA_<code>,
-- else the Unknown location with its code kept.
INSERT INTO core.fact_amazon_fba_inventory (snapshot_date_key, product_key, source_sku_code, fnsku, asin, item_condition, fulfillable_qty,
    reserved_qty, unsellable_qty, researching_qty, inbound_qty, warehouse_qty, total_qty, batch_id, source_row_number)
SELECT stg.date_key(a.snapshot_date), coalesce(p.product_key, -1), a.source_sku_code, a.fnsku, a.asin, a.item_condition, a.fulfillable_qty,
       a.reserved_qty, a.unsellable_qty, a.researching_qty, a.inbound_qty, a.warehouse_qty, a.total_qty, a.batch_id, a.source_row_number
FROM stg.amazon_fba_inventory a LEFT JOIN core.dim_product p ON p.sku_code = a.sku_code
WHERE a.snapshot_date BETWEEN (SELECT period_start FROM ctx) - 1 AND (SELECT period_end FROM ctx) + 1;

INSERT INTO core.fact_amazon_fba_ledger (ledger_date_key, fulfilment_centre, location_key, product_key, source_sku_code, fnsku, disposition,
    starting_qty, in_transit_between_warehouses_qty, receipts_qty, customer_shipments_qty, customer_returns_qty, vendor_returns_qty,
    warehouse_transfer_qty, found_qty, lost_qty, damaged_qty, disposed_qty, other_events_qty, unknown_events_qty, ending_qty,
    batch_id, source_row_number)
SELECT stg.date_key(l.ledger_date), l.fulfilment_centre, coalesce(la.location_key, dl.location_key, -1), coalesce(p.product_key, -1), l.source_sku_code,
       l.fnsku, coalesce(l.disposition, 'UNKNOWN'), l.starting_qty, l.in_transit_between_warehouses_qty, l.receipts_qty,
       l.customer_shipments_qty, l.customer_returns_qty, l.vendor_returns_qty, l.warehouse_transfer_qty, l.found_qty, l.lost_qty,
       l.damaged_qty, l.disposed_qty, l.other_events_qty, l.unknown_events_qty, l.ending_qty, l.batch_id, l.source_row_number
FROM stg.amazon_fba_ledger l
LEFT JOIN core.dim_product p ON p.sku_code = l.sku_code
LEFT JOIN lk_loc la ON la.source_name = 'AMAZON_FBA_LEDGER' AND la.source_field = 'Location' AND la.source_value = l.fulfilment_centre
LEFT JOIN core.dim_location dl ON dl.location_code = 'FBA_' || l.fulfilment_centre
WHERE l.ledger_date BETWEEN (SELECT period_start FROM ctx) AND (SELECT period_end FROM ctx) + 1;

-- --------------------------------------------------------------------- shipments (WMS dispatch, BR-017)
-- One row per outbound delivery. Channel from Site Location (ref.channel_alias), falling back to the channel of the
-- invoice it ships; order from that invoice. Status and payment type standardised through ref.code_mapping.
-- Everything ships from Bagru (Order Serving Location 'Warehouse' -> BAGRU_WH). Nothing unknown is guessed: -1.
-- 2.5: the WMS Invoice No is the marketplace's own invoice for most marketplace orders (M26-, M44-...), not the ERP
-- bill. A shipment is linked to its ERP bill(s) by, in order: Invoice No = bill number; Extern Order No = the order
-- number on the bill (retail ORDER_NUMBER / DOCREFNUM, domestic DOCREFNUM); Tracking No = the bill's AWB.
CREATE TEMP TABLE lk_invoice ON COMMIT DROP AS
SELECT bill_number, bill_fy_start, min(order_key) FILTER (WHERE order_key <> -1) AS order_key, min(channel_key) AS channel_key
FROM core.fact_sales_line GROUP BY bill_number, bill_fy_start;

CREATE TEMP TABLE lk_bill_ref ON COMMIT DROP AS          -- reference (order number or AWB) -> loaded bill
SELECT DISTINCT 'ORDER' AS ref_type, x.ref, x.bill_number, x.bill_fy_start FROM (
    SELECT order_number AS ref, bill_number, bill_fy_start FROM stg.retail_sales
    UNION ALL SELECT order_reference, bill_number, bill_fy_start FROM stg.domestic_sales) x
JOIN lk_invoice i USING (bill_number, bill_fy_start) WHERE x.ref IS NOT NULL
UNION
SELECT DISTINCT 'AWB', x.ref, x.bill_number, x.bill_fy_start FROM (
    SELECT awb AS ref, bill_number, bill_fy_start FROM stg.retail_sales
    UNION ALL SELECT awb, bill_number, bill_fy_start FROM stg.domestic_sales) x
JOIN lk_invoice i USING (bill_number, bill_fy_start) WHERE x.ref IS NOT NULL;
CREATE INDEX ON lk_bill_ref (ref_type, ref);

CREATE TEMP TABLE lk_shipment_bill ON COMMIT DROP AS      -- every ERP bill of each dispatch row, by the first key that links
WITH s AS (SELECT batch_id, source_row_number, invoice_number, external_order_number, tracking_number,
                  extract(year FROM order_date - INTERVAL '3 months')::INT AS order_fy_start FROM stg.wms_dispatch),
by_inv AS (SELECT s.batch_id, s.source_row_number, s.invoice_number AS bill_number, i.bill_fy_start, 'INVOICE' AS method
           FROM s JOIN lk_invoice i ON i.bill_number = s.invoice_number AND i.bill_fy_start = s.order_fy_start),
by_ord AS (SELECT s.batch_id, s.source_row_number, r.bill_number, r.bill_fy_start, 'ORDER' AS method
           FROM s JOIN lk_bill_ref r ON r.ref_type = 'ORDER' AND r.ref = s.external_order_number
           WHERE NOT EXISTS (SELECT 1 FROM by_inv b WHERE b.batch_id = s.batch_id AND b.source_row_number = s.source_row_number)),
by_awb AS (SELECT s.batch_id, s.source_row_number, r.bill_number, r.bill_fy_start, 'AWB' AS method
           FROM s JOIN lk_bill_ref r ON r.ref_type = 'AWB' AND r.ref = s.tracking_number
           WHERE NOT EXISTS (SELECT 1 FROM by_inv b WHERE b.batch_id = s.batch_id AND b.source_row_number = s.source_row_number)
             AND NOT EXISTS (SELECT 1 FROM by_ord o WHERE o.batch_id = s.batch_id AND o.source_row_number = s.source_row_number))
SELECT * FROM by_inv UNION ALL SELECT * FROM by_ord UNION ALL SELECT * FROM by_awb;
CREATE INDEX ON lk_shipment_bill (batch_id, source_row_number);

CREATE TEMP TABLE lk_shipment_link ON COMMIT DROP AS      -- one row per dispatch row: first bill, its order and channel
SELECT DISTINCT ON (b.batch_id, b.source_row_number) b.batch_id, b.source_row_number, b.bill_number, b.method,
       i.order_key, i.channel_key
FROM lk_shipment_bill b JOIN lk_invoice i USING (bill_number, bill_fy_start)
ORDER BY b.batch_id, b.source_row_number, i.order_key IS NULL, b.bill_number;

INSERT INTO core.fact_shipment (outbound_delivery_number, order_key, invoice_number, channel_key, fulfilment_location_key, courier_key,
    payment_type, tracking_number, shipment_status, shipment_status_raw, transporter_status, transporter_remarks, is_rto, is_on_hold,
    order_datetime, pick_datetime, pack_datetime, ship_datetime, delivery_datetime, ship_by_datetime, order_date_key, ship_date_key,
    delivery_date_key, delivery_qty, box_count, weight_kg, destination_pincode, batch_id, source_row_number,
    sales_bill_number, sales_link_method)
SELECT s.outbound_delivery_number, coalesce(inv.order_key, -1), s.invoice_number,
       coalesce(ch.channel_key, inv.channel_key, -1), coalesce(l.location_key, -1), coalesce(cr.courier_key, -1),
       CASE pay.standard_value WHEN 'PREPAID' THEN 'PREPAID' WHEN 'COD' THEN 'COD' ELSE 'OTHER' END,
       left(s.tracking_number, 60), coalesce(st.standard_value, 'UNMAPPED'), left(coalesce(s.status_raw, ''), 60),
       left(s.transporter_status, 60), s.transporter_remarks,
       coalesce(st.standard_value IN ('RTO_DELIVERED','RTO_INITIATED'), FALSE), coalesce(s.is_on_hold, FALSE),
       s.order_datetime, s.pick_datetime, s.pack_datetime, s.ship_datetime, s.delivery_datetime, s.ship_by_datetime,
       stg.date_key(s.order_date), stg.date_key(s.ship_datetime::DATE), stg.date_key(s.delivery_datetime::DATE),
       CASE WHEN s.delivery_qty >= 0 THEN s.delivery_qty END, CASE WHEN s.box_count >= 0 THEN s.box_count END,
       CASE WHEN s.weight_kg >= 0 THEN s.weight_kg END, left(s.destination_pincode, 10), s.batch_id, s.source_row_number,
       inv.bill_number, coalesce(inv.method, 'NONE')
FROM stg.wms_dispatch s
LEFT JOIN lk_chan ch ON ch.source_name = 'WMS_DISPATCH' AND ch.source_field = 'Site Location' AND ch.source_value = s.site_location
LEFT JOIN lk_shipment_link inv ON inv.batch_id = s.batch_id AND inv.source_row_number = s.source_row_number
LEFT JOIN lk_loc l ON l.source_name = 'WMS_DISPATCH' AND l.source_field = 'Order Serving Location' AND l.source_value = s.serving_location
LEFT JOIN core.dim_courier cr ON cr.courier_name = s.courier_name
LEFT JOIN ref.code_mapping st ON st.domain = 'SHIPMENT_STATUS' AND st.source_name = 'WMS_DISPATCH' AND st.source_value = s.status_raw
LEFT JOIN ref.code_mapping pay ON pay.domain = 'PAYMENT_TYPE' AND pay.source_name = 'WMS_DISPATCH' AND pay.source_value = s.order_type_raw
WHERE s.order_date BETWEEN (SELECT period_start FROM ctx) AND (SELECT period_end FROM ctx);

-- SKUs per shipment. A cell can list several SKUs with ONE combined quantity: a single-SKU row keeps the row quantity;
-- for several SKUs the quantity comes from the invoice line of that SKU when exactly one exists across the
-- shipment's linked bills (2.5: by invoice, order number or AWB); otherwise UNALLOCATED.
INSERT INTO core.bridge_shipment_sku (shipment_id, source_sku_code, product_key, quantity, quantity_source)
WITH skus AS (
    SELECT f.shipment_id, f.batch_id, f.source_row_number, f.delivery_qty, btrim(u.sku) AS source_sku_code,
           count(*) OVER (PARTITION BY f.shipment_id) AS n_skus
    FROM core.fact_shipment f
    JOIN stg.wms_dispatch s ON s.batch_id = f.batch_id AND s.source_row_number = f.source_row_number
    CROSS JOIN LATERAL (SELECT DISTINCT btrim(x) AS sku FROM unnest(string_to_array(s.sku_cell, ',')) x WHERE btrim(x) <> '') u),
inv AS (
    SELECT b.batch_id, b.source_row_number, stg.sku(l.source_sku_code) AS sku, sum(l.quantity) AS qty, count(*) AS n
    FROM lk_shipment_bill b JOIN core.fact_sales_line l ON l.bill_number = b.bill_number AND l.bill_fy_start = b.bill_fy_start
    GROUP BY b.batch_id, b.source_row_number, stg.sku(l.source_sku_code))
SELECT k.shipment_id, k.source_sku_code, coalesce(p.product_key, -1),
       CASE WHEN k.n_skus = 1 AND k.delivery_qty > 0 THEN k.delivery_qty WHEN k.n_skus > 1 AND i.n = 1 AND i.qty > 0 THEN i.qty END,
       CASE WHEN k.n_skus = 1 AND k.delivery_qty > 0 THEN 'SINGLE_SKU_ROW' WHEN k.n_skus > 1 AND i.n = 1 AND i.qty > 0 THEN 'INVOICE_LINE'
            ELSE 'UNALLOCATED' END
FROM skus k
LEFT JOIN core.dim_product p ON p.sku_code = stg.sku(k.source_sku_code)
LEFT JOIN inv i ON i.batch_id = k.batch_id AND i.source_row_number = k.source_row_number AND i.sku = stg.sku(k.source_sku_code);

-- 2.7 exact rules for what is still unallocated (both follow from the row's total; nothing is guessed):
-- ONE_EACH: row quantity = number of SKUs listed, so each shipped exactly 1.
UPDATE core.bridge_shipment_sku b SET quantity = 1, quantity_source = 'ONE_EACH'
FROM core.fact_shipment f
WHERE f.shipment_id = b.shipment_id AND b.quantity_source = 'UNALLOCATED'
  AND f.delivery_qty = (SELECT count(*) FROM core.bridge_shipment_sku x WHERE x.shipment_id = b.shipment_id)
  AND NOT EXISTS (SELECT 1 FROM core.bridge_shipment_sku x WHERE x.shipment_id = b.shipment_id AND x.quantity_source <> 'UNALLOCATED');
-- REMAINDER: the only unallocated SKU of a row whose other SKUs are known gets the rest of the row quantity.
UPDATE core.bridge_shipment_sku b SET quantity = r.rest, quantity_source = 'REMAINDER'
FROM (SELECT x.shipment_id, f.delivery_qty - sum(x.quantity) AS rest
      FROM core.bridge_shipment_sku x JOIN core.fact_shipment f USING (shipment_id)
      GROUP BY x.shipment_id, f.delivery_qty
      HAVING count(*) FILTER (WHERE x.quantity_source = 'UNALLOCATED') = 1) r
WHERE r.shipment_id = b.shipment_id AND b.quantity_source = 'UNALLOCATED' AND r.rest > 0;

-- --------------------------------------------------------------------- return reasons (2.13)
-- Amazon FBA customer returns: one row per returned unit with Amazon's reason and condition. Units only; the value of
-- a return stays with the ERP credit note (fact_return_line). Channel: Amazon FBA (these are Amazon-fulfilled orders).
INSERT INTO core.fact_return_reason_line (source_name, return_date_key, channel_key, product_key, source_sku_code, order_number,
    reason_code, disposition, fulfilment_centre, quantity, batch_id, source_row_number)
SELECT 'AMAZON_CUSTOMER_RETURNS', stg.date_key(s.return_date),
       coalesce((SELECT channel_key FROM core.dim_channel WHERE channel_code = 'AMAZON_FBA'), -1),
       coalesce(p.product_key, -1), s.source_sku_code, s.order_number, coalesce(s.reason_code, 'NO_REASON_GIVEN'),
       s.disposition, s.fulfilment_centre, s.quantity, s.batch_id, s.source_row_number
FROM stg.amazon_returns s
LEFT JOIN core.dim_product p ON p.sku_code = s.sku_code
WHERE s.quantity > 0 AND s.return_date BETWEEN (SELECT period_start FROM ctx) AND (SELECT period_end FROM ctx);

-- --------------------------------------------------------------------- goods-receipt register (2.14)
-- Every GRN line with its own date. Purchase vs return-inward (BR-031): the PO's Document Remark when the PO is in the
-- Pending PO export; else what that supplier's POs in the export are (a supplier with only Return POs = return-inward);
-- else PURCHASE (the register's POs missing from the export are closed factory POs). Received at Bagru (BR-032).
INSERT INTO core.fact_grn_line (grn_number, grn_date_key, partner_key, supplier_name, po_number, po_date_key, po_line_id, product_key,
    source_sku_code, receiving_location_key, received_qty, rate, amount, document_type, document_type_basis, batch_id, source_row_number)
SELECT g.grn_number, stg.date_key(g.grn_date), coalesce(pt.partner_key, -1), g.supplier_name, g.po_number, stg.date_key(g.po_date),
       pol.po_line_id, coalesce(p.product_key, -1), g.source_sku_code,
       coalesce((SELECT dl.location_key FROM core.dim_location dl JOIN meta.pipeline_setting ps
                 ON ps.setting_key = 'goods_receipt_location' AND dl.location_code = ps.setting_value), -1),
       g.received_qty, g.rate, g.amount,
       coalesce(po.document_type, sp.document_type, 'PURCHASE'),
       CASE WHEN po.document_type IS NOT NULL THEN 'PO_REMARK' WHEN sp.document_type IS NOT NULL THEN 'SUPPLIER_POS' ELSE 'DEFAULT_PURCHASE' END,
       g.batch_id, g.source_row_number
FROM stg.grn_register g
LEFT JOIN core.dim_partner pt ON pt.partner_name = g.supplier_name AND pt.partner_role = 'SUPPLIER'
LEFT JOIN core.dim_product p ON p.sku_code = g.sku_code
LEFT JOIN (SELECT po_number, min(document_type) AS document_type FROM core.fact_purchase_order_line
           WHERE document_type IN ('PURCHASE','RETURN') GROUP BY po_number HAVING count(DISTINCT document_type) = 1) po
       ON po.po_number = g.po_number
LEFT JOIN (SELECT f.partner_key, min(f.document_type) AS document_type FROM core.fact_purchase_order_line f
           WHERE f.document_type IN ('PURCHASE','RETURN') GROUP BY f.partner_key HAVING count(DISTINCT f.document_type) = 1) sp
       ON sp.partner_key = pt.partner_key
LEFT JOIN LATERAL (SELECT f.po_line_id FROM core.fact_purchase_order_line f
                   WHERE f.po_number = g.po_number AND f.product_key = p.product_key ORDER BY f.line_occurrence LIMIT 1) pol ON TRUE
WHERE g.received_qty > 0 AND g.grn_date BETWEEN (SELECT period_start FROM ctx) AND (SELECT period_end FROM ctx);

-- Amazon seller-fulfilled returns (2.17): self-shipped Amazon orders, same table as the FBA returns. Units and reason
-- only; no condition on return in this report. Channel: Amazon self-ship.
INSERT INTO core.fact_return_reason_line (source_name, return_date_key, channel_key, product_key, source_sku_code, order_number,
    reason_code, disposition, fulfilment_centre, quantity, batch_id, source_row_number)
SELECT 'AMAZON_SELLER_RETURNS', stg.date_key(s.return_date),
       coalesce((SELECT channel_key FROM core.dim_channel WHERE channel_code = 'AMAZON_SELF_SHIP'), -1),
       coalesce(p.product_key, -1), s.source_sku_code, s.order_number, coalesce(s.reason_code, 'NO_REASON_GIVEN'),
       NULL, NULL, s.quantity, s.batch_id, s.source_row_number
FROM stg.amazon_seller_returns s
LEFT JOIN core.dim_product p ON p.sku_code = s.sku_code
WHERE s.quantity > 0 AND s.return_date BETWEEN (SELECT period_start FROM ctx) AND (SELECT period_end FROM ctx);

-- --------------------------------------------------------------------- ERP document movement summary (2.17)
-- Units per product and ERP document type for the newest report whose period lies inside the build period. A document
-- type counts as 'in other exports' unless ref.code_mapping (ERP_DOCUMENT_COVERAGE) says NOT_IN_EXPORTS: an unmapped
-- type is never used to explain stock (and is reported by the check erp_document_type_unmapped).
INSERT INTO core.fact_erp_document_movement (source_name, period_from, period_to, product_key, source_sku_code, document_type,
    is_in_other_exports, quantity, value_amount, batch_id, source_row_number)
SELECT 'ERP_DOC_STOCK_MOVEMENT', s.period_from, s.period_to, coalesce(p.product_key, -1), s.source_sku_code, s.document_type,
       coalesce(cm.standard_value, 'IN_OTHER_EXPORTS') <> 'NOT_IN_EXPORTS', s.quantity, s.value_amount, s.batch_id, s.source_row_number
FROM stg.erp_doc_stock_movement s
LEFT JOIN core.dim_product p ON p.sku_code = s.sku_code
LEFT JOIN ref.code_mapping cm ON cm.domain = 'ERP_DOCUMENT_COVERAGE' AND cm.source_name = 'ERP_DOC_STOCK_MOVEMENT' AND cm.source_value = s.document_type
WHERE s.quantity <> 0
  AND s.batch_id = (SELECT max(x.batch_id) FROM stg.erp_doc_stock_movement x
                    WHERE x.period_from >= (SELECT period_start FROM ctx) AND x.period_to <= (SELECT period_end FROM ctx));

-- --------------------------------------------------------------------- 2.18 planning fields per product (team reorder sheet)
INSERT INTO core.dim_product_planning (as_of_date, product_key, source_sku_code, list_group, is_top_40, grade, on_amazon_now,
    on_instamart, launch_date, replacement_sku_code, factory_name, moq, mlt_days, mlt_as_written, sheet_po_pending_qty,
    sheet_po_delivery_date, sheet_warehouse_stock, batch_id, source_row_number)
SELECT s.as_of_date, coalesce(p.product_key, -1), s.source_sku_code, s.list_group, s.is_top_40, s.grade, s.on_amazon_now,
       s.on_instamart, s.launch_date, s.replacement_sku_code, s.factory_name, s.moq, s.mlt_days, s.mlt_as_written,
       s.sheet_po_pending_qty, s.sheet_po_delivery_date, s.sheet_warehouse_stock, s.batch_id, s.source_row_number
FROM stg.sku_planning_master s
LEFT JOIN core.dim_product p ON p.sku_code = s.sku_code;

-- =============================================================================
-- 340  Schema 2.26 (1 Dec 2026): Amazon through the Selling Partner API.
--  * The daily export (expand-data-sync, sync/amazon.py; Seller Central app "Ellementry Analytics") downloads four
--    reports; loader.normalise_amazon_api converts them:
--      FBA customer returns  -> AMAZON_CUSTOMER_RETURNS (existing source; latest file per return day, as before)
--      self-ship returns     -> AMAZON_SELLER_RETURNS (existing source; latest file per return line, as before)
--      FBA inventory         -> AMAZON_FBA_INVENTORY (new): Amazon's stock per listing SKU on the download day
--      FBA inventory ledger  -> AMAZON_FBA_LEDGER (new): daily movements and balance per Amazon warehouse and condition
--  * Amazon's stock is Amazon's own count of the FBA stock the ERP already holds at its FBA_* locations: it is shown next
--    to the ERP's (mart.v_amazon_fba_inventory_latest, mart.v_amazon_fba_stock_check) and never added to our stock.
-- IF NOT EXISTS / ON CONFLICT: a fresh build already has the raw tables from 070.
-- =============================================================================

INSERT INTO meta.source_registry (source_name, source_system, description, grain, load_type, natural_key, date_format, known_issues) VALUES
('AMAZON_FBA_INVENTORY', 'AMAZON', 'Amazon FBA inventory per listing SKU (Selling Partner API GET_FBA_MYI_UNSUPPRESSED_INVENTORY_DATA)',
 'One row per listing SKU (MSKU) and condition', 'POINT_IN_TIME_SNAPSHOT', 'sku', 'n/a (as-of = the day it was downloaded)',
 'Listing SKUs carry suffixes (-FBA, _New ...) that are stripped to match our SKU; Amazon''s count, not the ERP''s'),
('AMAZON_FBA_LEDGER', 'AMAZON', 'Amazon FBA inventory ledger summary, daily per Amazon warehouse and condition (GET_LEDGER_SUMMARY_VIEW_DATA)',
 'One row per day x warehouse (Location) x listing SKU x condition (Disposition)', 'TRANSACTIONAL', 'Date + Location + MSKU + Disposition',
 'yyyy-mm-dd (normalised from mm/dd/yyyy)',
 'Daily files overlap (the last 7 days): the newest file wins per day. The latest day may not be complete at download')
ON CONFLICT (source_name) DO NOTHING;

-- AMAZON_FBA_INVENTORY
CREATE TABLE IF NOT EXISTS raw.amazon_fba_inventory (
    batch_id           BIGINT  NOT NULL REFERENCES meta.load_batch (batch_id),
    source_row_number  INTEGER NOT NULL,
    sku                                      TEXT,
    fnsku                                    TEXT,
    asin                                     TEXT,
    product_name                             TEXT,
    condition                                TEXT,
    your_price                               TEXT,
    mfn_listing_exists                       TEXT,
    mfn_fulfillable_quantity                 TEXT,
    afn_listing_exists                       TEXT,
    afn_warehouse_quantity                   TEXT,
    afn_fulfillable_quantity                 TEXT,
    afn_unsellable_quantity                  TEXT,
    afn_reserved_quantity                    TEXT,
    afn_total_quantity                       TEXT,
    per_unit_volume                          TEXT,
    afn_inbound_working_quantity             TEXT,
    afn_inbound_shipped_quantity             TEXT,
    afn_inbound_receiving_quantity           TEXT,
    afn_researching_quantity                 TEXT,
    afn_reserved_future_supply               TEXT,
    afn_future_supply_buyable                TEXT,
    afn_fc_transfer_quantity                 TEXT,
    afn_onhand_buyable_quantity              TEXT,
    store                                    TEXT,
    PRIMARY KEY (batch_id, source_row_number)
);
COMMENT ON TABLE raw.amazon_fba_inventory IS 'As received from AMAZON_FBA_INVENTORY. Contract: loader/contracts/AMAZON_FBA_INVENTORY.json';
COMMENT ON COLUMN raw.amazon_fba_inventory.sku IS 'Source header: sku';
COMMENT ON COLUMN raw.amazon_fba_inventory.fnsku IS 'Source header: fnsku';
COMMENT ON COLUMN raw.amazon_fba_inventory.asin IS 'Source header: asin';
COMMENT ON COLUMN raw.amazon_fba_inventory.product_name IS 'Source header: product-name';
COMMENT ON COLUMN raw.amazon_fba_inventory.condition IS 'Source header: condition';
COMMENT ON COLUMN raw.amazon_fba_inventory.your_price IS 'Source header: your-price';
COMMENT ON COLUMN raw.amazon_fba_inventory.mfn_listing_exists IS 'Source header: mfn-listing-exists';
COMMENT ON COLUMN raw.amazon_fba_inventory.mfn_fulfillable_quantity IS 'Source header: mfn-fulfillable-quantity';
COMMENT ON COLUMN raw.amazon_fba_inventory.afn_listing_exists IS 'Source header: afn-listing-exists';
COMMENT ON COLUMN raw.amazon_fba_inventory.afn_warehouse_quantity IS 'Source header: afn-warehouse-quantity';
COMMENT ON COLUMN raw.amazon_fba_inventory.afn_fulfillable_quantity IS 'Source header: afn-fulfillable-quantity';
COMMENT ON COLUMN raw.amazon_fba_inventory.afn_unsellable_quantity IS 'Source header: afn-unsellable-quantity';
COMMENT ON COLUMN raw.amazon_fba_inventory.afn_reserved_quantity IS 'Source header: afn-reserved-quantity';
COMMENT ON COLUMN raw.amazon_fba_inventory.afn_total_quantity IS 'Source header: afn-total-quantity';
COMMENT ON COLUMN raw.amazon_fba_inventory.per_unit_volume IS 'Source header: per-unit-volume';
COMMENT ON COLUMN raw.amazon_fba_inventory.afn_inbound_working_quantity IS 'Source header: afn-inbound-working-quantity';
COMMENT ON COLUMN raw.amazon_fba_inventory.afn_inbound_shipped_quantity IS 'Source header: afn-inbound-shipped-quantity';
COMMENT ON COLUMN raw.amazon_fba_inventory.afn_inbound_receiving_quantity IS 'Source header: afn-inbound-receiving-quantity';
COMMENT ON COLUMN raw.amazon_fba_inventory.afn_researching_quantity IS 'Source header: afn-researching-quantity';
COMMENT ON COLUMN raw.amazon_fba_inventory.afn_reserved_future_supply IS 'Source header: afn-reserved-future-supply';
COMMENT ON COLUMN raw.amazon_fba_inventory.afn_future_supply_buyable IS 'Source header: afn-future-supply-buyable';
COMMENT ON COLUMN raw.amazon_fba_inventory.afn_fc_transfer_quantity IS 'Source header: afn-fc-transfer-quantity';
COMMENT ON COLUMN raw.amazon_fba_inventory.afn_onhand_buyable_quantity IS 'Source header: afn-onhand-buyable-quantity';
COMMENT ON COLUMN raw.amazon_fba_inventory.store IS 'Source header: store';

-- AMAZON_FBA_LEDGER
CREATE TABLE IF NOT EXISTS raw.amazon_fba_ledger (
    batch_id           BIGINT  NOT NULL REFERENCES meta.load_batch (batch_id),
    source_row_number  INTEGER NOT NULL,
    date                                     TEXT,
    fnsku                                    TEXT,
    asin                                     TEXT,
    msku                                     TEXT,
    title                                    TEXT,
    disposition                              TEXT,
    starting_warehouse_balance               TEXT,
    in_transit_between_warehouses            TEXT,
    receipts                                 TEXT,
    customer_shipments                       TEXT,
    customer_returns                         TEXT,
    vendor_returns                           TEXT,
    warehouse_transfer_in_out                TEXT,
    found                                    TEXT,
    lost                                     TEXT,
    damaged                                  TEXT,
    disposed                                 TEXT,
    other_events                             TEXT,
    ending_warehouse_balance                 TEXT,
    unknown_events                           TEXT,
    location                                 TEXT,
    PRIMARY KEY (batch_id, source_row_number)
);
COMMENT ON TABLE raw.amazon_fba_ledger IS 'As received from AMAZON_FBA_LEDGER. Contract: loader/contracts/AMAZON_FBA_LEDGER.json';
COMMENT ON COLUMN raw.amazon_fba_ledger.date IS 'Source header: Date';
COMMENT ON COLUMN raw.amazon_fba_ledger.fnsku IS 'Source header: FNSKU';
COMMENT ON COLUMN raw.amazon_fba_ledger.asin IS 'Source header: ASIN';
COMMENT ON COLUMN raw.amazon_fba_ledger.msku IS 'Source header: MSKU';
COMMENT ON COLUMN raw.amazon_fba_ledger.title IS 'Source header: Title';
COMMENT ON COLUMN raw.amazon_fba_ledger.disposition IS 'Source header: Disposition';
COMMENT ON COLUMN raw.amazon_fba_ledger.starting_warehouse_balance IS 'Source header: Starting Warehouse Balance';
COMMENT ON COLUMN raw.amazon_fba_ledger.in_transit_between_warehouses IS 'Source header: In Transit Between Warehouses';
COMMENT ON COLUMN raw.amazon_fba_ledger.receipts IS 'Source header: Receipts';
COMMENT ON COLUMN raw.amazon_fba_ledger.customer_shipments IS 'Source header: Customer Shipments';
COMMENT ON COLUMN raw.amazon_fba_ledger.customer_returns IS 'Source header: Customer Returns';
COMMENT ON COLUMN raw.amazon_fba_ledger.vendor_returns IS 'Source header: Vendor Returns';
COMMENT ON COLUMN raw.amazon_fba_ledger.warehouse_transfer_in_out IS 'Source header: Warehouse Transfer In/Out';
COMMENT ON COLUMN raw.amazon_fba_ledger.found IS 'Source header: Found';
COMMENT ON COLUMN raw.amazon_fba_ledger.lost IS 'Source header: Lost';
COMMENT ON COLUMN raw.amazon_fba_ledger.damaged IS 'Source header: Damaged';
COMMENT ON COLUMN raw.amazon_fba_ledger.disposed IS 'Source header: Disposed';
COMMENT ON COLUMN raw.amazon_fba_ledger.other_events IS 'Source header: Other Events';
COMMENT ON COLUMN raw.amazon_fba_ledger.ending_warehouse_balance IS 'Source header: Ending Warehouse Balance';
COMMENT ON COLUMN raw.amazon_fba_ledger.unknown_events IS 'Source header: Unknown Events';
COMMENT ON COLUMN raw.amazon_fba_ledger.location IS 'Source header: Location';

CREATE TABLE IF NOT EXISTS core.fact_amazon_fba_inventory (
    amazon_fba_inventory_id BIGINT       GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    snapshot_date_key      INTEGER       NOT NULL REFERENCES core.dim_date (date_key),
    product_key            INTEGER       NOT NULL REFERENCES core.dim_product (product_key),
    source_sku_code        VARCHAR(80)   NOT NULL,
    fnsku                  VARCHAR(20),
    asin                   VARCHAR(20),
    item_condition         VARCHAR(30),
    fulfillable_qty        NUMERIC(14,3),
    reserved_qty           NUMERIC(14,3),
    unsellable_qty         NUMERIC(14,3),
    researching_qty        NUMERIC(14,3),
    inbound_qty            NUMERIC(14,3),
    warehouse_qty          NUMERIC(14,3),
    total_qty              NUMERIC(14,3),
    batch_id               BIGINT        NOT NULL REFERENCES meta.load_batch (batch_id),
    source_row_number      INTEGER       NOT NULL
);
COMMENT ON TABLE core.fact_amazon_fba_inventory IS 'Amazon''s own count of our FBA stock per listing SKU and day (AMAZON_FBA_INVENTORY). Shown next to the ERP''s FBA stock, never added to it.';
COMMENT ON COLUMN core.fact_amazon_fba_inventory.source_sku_code IS 'Amazon listing SKU (MSKU) exactly as written; our SKU is it without suffixes like -FBA';
COMMENT ON COLUMN core.fact_amazon_fba_inventory.fulfillable_qty IS 'afn-fulfillable-quantity: in Amazon warehouses and can be sold';
COMMENT ON COLUMN core.fact_amazon_fba_inventory.reserved_qty IS 'afn-reserved-quantity: held for orders or being moved between Amazon warehouses';
COMMENT ON COLUMN core.fact_amazon_fba_inventory.unsellable_qty IS 'afn-unsellable-quantity: damaged or defective, cannot be sold';
COMMENT ON COLUMN core.fact_amazon_fba_inventory.researching_qty IS 'afn-researching-quantity: Amazon is looking for it';
COMMENT ON COLUMN core.fact_amazon_fba_inventory.inbound_qty IS 'Inbound to Amazon: working + shipped + receiving';
COMMENT ON COLUMN core.fact_amazon_fba_inventory.warehouse_qty IS 'afn-warehouse-quantity: physically in Amazon warehouses (fulfillable + unsellable + reserved)';
COMMENT ON COLUMN core.fact_amazon_fba_inventory.total_qty IS 'afn-total-quantity: warehouse quantity plus inbound';

CREATE TABLE IF NOT EXISTS core.fact_amazon_fba_ledger (
    amazon_fba_ledger_id   BIGINT        GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ledger_date_key        INTEGER       NOT NULL REFERENCES core.dim_date (date_key),
    fulfilment_centre      VARCHAR(20)   NOT NULL,
    location_key           INTEGER       NOT NULL REFERENCES core.dim_location (location_key),
    product_key            INTEGER       NOT NULL REFERENCES core.dim_product (product_key),
    source_sku_code        VARCHAR(80)   NOT NULL,
    fnsku                  VARCHAR(20),
    disposition            VARCHAR(30)   NOT NULL,
    starting_qty           NUMERIC(14,3),
    in_transit_between_warehouses_qty NUMERIC(14,3),
    receipts_qty           NUMERIC(14,3),
    customer_shipments_qty NUMERIC(14,3),
    customer_returns_qty   NUMERIC(14,3),
    vendor_returns_qty     NUMERIC(14,3),
    warehouse_transfer_qty NUMERIC(14,3),
    found_qty              NUMERIC(14,3),
    lost_qty               NUMERIC(14,3),
    damaged_qty            NUMERIC(14,3),
    disposed_qty           NUMERIC(14,3),
    other_events_qty       NUMERIC(14,3),
    unknown_events_qty     NUMERIC(14,3),
    ending_qty             NUMERIC(14,3),
    batch_id               BIGINT        NOT NULL REFERENCES meta.load_batch (batch_id),
    source_row_number      INTEGER       NOT NULL
);
COMMENT ON TABLE core.fact_amazon_fba_ledger IS 'Amazon FBA inventory ledger: per day, Amazon warehouse, listing SKU and condition, the movements and the ending balance (AMAZON_FBA_LEDGER). Amazon''s count, never added to our stock.';
COMMENT ON COLUMN core.fact_amazon_fba_ledger.fulfilment_centre IS 'Amazon warehouse code as Amazon writes it (e.g. DED3); location_key is the ERP location FBA_<code>, -1 if the ERP has none';
COMMENT ON COLUMN core.fact_amazon_fba_ledger.disposition IS 'Condition: SELLABLE, CUSTOMER_DAMAGED, WAREHOUSE_DAMAGED, CARRIER_DAMAGED, DISTRIBUTOR_DAMAGED, DEFECTIVE ...';
COMMENT ON COLUMN core.fact_amazon_fba_ledger.ending_qty IS 'Ending Warehouse Balance: units at this warehouse in this condition at the end of the day';
COMMENT ON COLUMN core.fact_amazon_fba_ledger.customer_shipments_qty IS 'Customer Shipments: units shipped to customers (negative)';
COMMENT ON COLUMN core.fact_amazon_fba_ledger.lost_qty IS 'Lost: units Amazon lost (negative); Found is the opposite';

INSERT INTO meta.schema_version (version, migration_file, description)
VALUES ('2.26', '340_amazon_api.sql', 'Amazon Selling Partner API: FBA inventory and ledger sources and facts; API returns into the existing returns sources')
ON CONFLICT (migration_file) DO NOTHING;

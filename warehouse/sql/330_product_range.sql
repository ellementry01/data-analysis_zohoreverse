-- =============================================================================
-- 330  Schema 2.25 (1 Dec 2026): the owner's product range master decides which products we sell now.
--  * PRODUCT_RANGE: the owner's master ("NEw mastor - Nov -2026.xlsx", sheet "New Mastor Recomendation"), normalised by
--    loader.normalise_product_range to one row per SKU with the owner's decision Keep / Remove (photos dropped). Loaded with
--    --as-of = the master's date; every version is kept, the newest one is used.
--  * Owner, 1 Dec 2026: "the current selling products are only those marked Keep". With a PRODUCT_RANGE loaded, a trading
--    product is CONTINUED when the newest master marks it Keep and DISCONTINUED otherwise (marked Remove, or not in the
--    master at all). The September master (PRODUCT_MASTER) decided this before; it is still used if no range is loaded.
--  * A SKU in the master that has never been sold, stocked or ordered is added to dim_product, so a new Keep product is
--    there before its first sale (rule in transform/sql/20_dims.sql).
-- IF NOT EXISTS / ON CONFLICT: a fresh build already has the raw table from 070.
-- =============================================================================

INSERT INTO meta.source_registry (source_name, source_system, description, grain, load_type, natural_key, date_format, known_issues)
VALUES ('PRODUCT_RANGE', 'PRODUCT_MASTER', 'Owner''s product range master: Keep / Remove per SKU (decides CONTINUED / DISCONTINUED), with range, status, supplier, cost and MRP',
        'One row per SKU for the master date (--as-of)', 'MASTER', 'SKU + master date', 'n/a',
        'Kept by hand; three columns are headed Status (told apart by position in the normaliser); MOQ and MRT are empty in the Nov 2026 master')
ON CONFLICT (source_name) DO NOTHING;

-- PRODUCT_RANGE
CREATE TABLE IF NOT EXISTS raw.product_range (
    batch_id           BIGINT  NOT NULL REFERENCES meta.load_batch (batch_id),
    source_row_number  INTEGER NOT NULL,
    sku                                      TEXT,
    product_name                             TEXT,
    range                                    TEXT,
    category                                 TEXT,
    status                                   TEXT,
    decision                                 TEXT,
    season                                   TEXT,
    net_sale_qty                             TEXT,
    net_sale_value                           TEXT,
    wb_top_sku                               TEXT,
    mp_top_sku                               TEXT,
    qc_top_sku                               TEXT,
    furniture_status                         TEXT,
    wh_stock                                 TEXT,
    pending_order                            TEXT,
    supplier                                 TEXT,
    cost                                     TEXT,
    mrp                                      TEXT,
    moq                                      TEXT,
    mrt                                      TEXT,
    components                               TEXT,
    PRIMARY KEY (batch_id, source_row_number)
);
COMMENT ON TABLE raw.product_range IS 'As received from PRODUCT_RANGE. Contract: loader/contracts/PRODUCT_RANGE.json';
COMMENT ON COLUMN raw.product_range.sku IS 'Source header: SKU';
COMMENT ON COLUMN raw.product_range.product_name IS 'Source header: Product Name';
COMMENT ON COLUMN raw.product_range.range IS 'Source header: Range';
COMMENT ON COLUMN raw.product_range.category IS 'Source header: Category';
COMMENT ON COLUMN raw.product_range.status IS 'Source header: Status';
COMMENT ON COLUMN raw.product_range.decision IS 'Source header: Decision';
COMMENT ON COLUMN raw.product_range.season IS 'Source header: Season';
COMMENT ON COLUMN raw.product_range.net_sale_qty IS 'Source header: Net Sale Qty';
COMMENT ON COLUMN raw.product_range.net_sale_value IS 'Source header: Net Sale Value';
COMMENT ON COLUMN raw.product_range.wb_top_sku IS 'Source header: WB Top SKU';
COMMENT ON COLUMN raw.product_range.mp_top_sku IS 'Source header: MP Top SKU';
COMMENT ON COLUMN raw.product_range.qc_top_sku IS 'Source header: QC Top SKU';
COMMENT ON COLUMN raw.product_range.furniture_status IS 'Source header: Furniture Status';
COMMENT ON COLUMN raw.product_range.wh_stock IS 'Source header: WH Stock';
COMMENT ON COLUMN raw.product_range.pending_order IS 'Source header: Pending Order';
COMMENT ON COLUMN raw.product_range.supplier IS 'Source header: Supplier';
COMMENT ON COLUMN raw.product_range.cost IS 'Source header: Cost';
COMMENT ON COLUMN raw.product_range.mrp IS 'Source header: MRP';
COMMENT ON COLUMN raw.product_range.moq IS 'Source header: MOQ';
COMMENT ON COLUMN raw.product_range.mrt IS 'Source header: MRT';
COMMENT ON COLUMN raw.product_range.components IS 'Source header: Components';

INSERT INTO meta.schema_version (version, migration_file, description)
VALUES ('2.25', '330_product_range.sql', 'Owner''s product range master (PRODUCT_RANGE): Keep = CONTINUED, everything else DISCONTINUED')
ON CONFLICT (migration_file) DO NOTHING;

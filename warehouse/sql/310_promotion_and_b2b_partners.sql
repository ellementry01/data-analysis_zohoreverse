-- =============================================================================
-- 310  Schema 2.23 (27 Nov 2026): sales promotion lines, and the B2B party master (owner).
--  * Products billed at Rs 0-3 a unit are SALES PROMOTION, not sales (owner, 27 Nov 2026; settles D-023 'near-free lines'):
--    core.fact_sales_line.is_promotion marks them (trading items with unit_rate <= promotion_max_unit_rate). The stock still
--    leaves the location (new movement type PROMOTION); the units are left out of units sold (mart.v_net_sales_daily
--    units_sold; shown as promotion_units) and so out of average prices and the reorder forecast. The few rupees billed stay
--    in net sales, so totals still agree with the invoice files.
--    Sundry Customer is excluded (promotion_exclude_partners): a real customer billed at Rs 1 to hold stock while an order
--    or payment is pending; those lines stay sales.
--  * Seeds: 184 customers of the owner's party master (B2B retail and gifting partners) become B2B_CUSTOMER (outright);
--    22 corrugated gift boxes (billed at Rs 12-72, usually free) become PACKAGING (gifting material, not product sales).
-- =============================================================================

ALTER TABLE core.fact_sales_line ADD COLUMN IF NOT EXISTS is_promotion BOOLEAN NOT NULL DEFAULT FALSE;
COMMENT ON COLUMN core.fact_sales_line.is_promotion IS
    'Sales promotion: a trading item billed at or below promotion_max_unit_rate (Rs 3) a unit. Stock leaves, but not a sale (owner, 27 Nov 2026)';

INSERT INTO core.dim_movement_type (movement_type_key, movement_code, movement_name, stock_effect, description)
VALUES (19, 'PROMOTION', 'Sales promotion', -1,
        'Product given away for sales promotion (billed at Rs 0-3 a unit): stock leaves the location, not counted as sold (owner, 27 Nov 2026)')
ON CONFLICT (movement_type_key) DO NOTHING;

INSERT INTO meta.pipeline_setting (setting_key, setting_value, description)
VALUES ('promotion_max_unit_rate', '3',
        'Trading items billed at or below this unit rate (Rs, excl. GST) are sales promotion, not sales (owner, 27 Nov 2026)')
ON CONFLICT (setting_key) DO NOTHING;

INSERT INTO meta.pipeline_setting (setting_key, setting_value, description)
VALUES ('promotion_exclude_partners', 'Sundry Customer',
        'Customers whose Rs 0-3 bills are NOT promotion (comma-separated): Sundry Customer is a real customer billed at Rs 1 to hold stock while an order or payment is pending (owner, 27 Nov 2026)')
ON CONFLICT (setting_key) DO NOTHING;

INSERT INTO meta.schema_version (version, migration_file, description)
VALUES ('2.23', '310_promotion_and_b2b_partners.sql', 'Sales promotion lines (billed at Rs 0-3: stock out, not sold); B2B party master partners (seeds)')
ON CONFLICT (migration_file) DO NOTHING;

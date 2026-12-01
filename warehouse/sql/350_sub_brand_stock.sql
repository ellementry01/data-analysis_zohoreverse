-- =============================================================================
-- 350  Schema 2.27 (1 Dec 2026): sub-brand stock kept apart from Ellementry's.
--  * Owner, 1 Dec 2026 (issue D-073): DFAL is an Ellementry sub-brand sold only on Amazon; it is closed for now and will
--    start again. Its stock (ERP location '08 Essential - DFAL') counts as sellable, but NOT as Ellementry stock: it is
--    kept different.
--  * New location type SUB_BRAND. The location master gives DFAL this type with is_sellable_stock = TRUE.
--  * The transform keeps SUB_BRAND locations out of mart.v_stock_position_latest and mart.v_stock_position_daily (so out
--    of the Ellementry stock tiles, days of cover and slow stock) and shows them on their own in
--    mart.v_sub_brand_stock_latest (app dataset sub_brand_stock_latest), as with the platforms' stock (2.24).
-- =============================================================================
ALTER TABLE ref.location_master DROP CONSTRAINT location_master_location_type_check;
ALTER TABLE ref.location_master ADD CONSTRAINT location_master_location_type_check CHECK (location_type IN (
    'CENTRAL_WAREHOUSE','REGIONAL_WAREHOUSE','OFFLINE_WAREHOUSE','OWN_STORE','POPUP_STORE','FRANCHISE_STORE',
    'AMAZON_FBA','QC_FEEDER_WAREHOUSE','QC_PLATFORM_FACILITY','REPAIR_DAMAGE','HEAD_OFFICE',
    'PARTNER_CONSIGNMENT','EMPLOYEE_HOLDING','SUB_BRAND','OTHER'));

INSERT INTO meta.schema_version (version, migration_file, description)
VALUES ('2.27', '350_sub_brand_stock.sql', 'Location type SUB_BRAND (DFAL): sellable stock kept apart from Ellementry stock, own view mart.v_sub_brand_stock_latest')
ON CONFLICT (migration_file) DO NOTHING;

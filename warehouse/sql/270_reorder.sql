-- =============================================================================
-- 270  Schema 2.19 (18 Nov 2026): reorder check, replacing the 2.18 60-day rule.
--  * The owner's rules (forecast from last year's months x a growth factor, ideal stock = forecast for MLT + 30 days + 50% of
--    MOQ, order trigger by grade, order quantity to cover 4 months after arrival) are worked out in the app so the owner can
--    edit the settings on the dashboard. The warehouse supplies the plain facts: mart.v_reorder_sales_monthly,
--    mart.v_reorder_inputs and mart.v_reorder_data_quality (created by transform/sql/70_marts.sql).
--  * Scope is the Bagru warehouse only. Sales counted are all retail sales, net of returns, in every channel except the codes
--    in reorder.excluded_channels.
--  * The 2.18 settings no longer apply and are removed; the reorder sheet loader and core.dim_product_planning stay.
-- =============================================================================
DELETE FROM meta.pipeline_setting WHERE setting_key LIKE 'availability.%';

INSERT INTO meta.pipeline_setting (setting_key, setting_value, description) VALUES
('reorder.excluded_channels', 'B2B,EXPORT_DIRECT,EXPORT_VIA_DILEEP,#UNKNOWN,BLINKIT',
 'Channel codes whose sales do not count towards the reorder forecast: B2B and export orders to a business, sales with no known channel (kept out and counted in a data check), and Blinkit, whose ERP lines are partner credit notes, not sales (owner, 18 Nov 2026: only B2B orders to a business are left out; franchise, shop-in-shop and stores count because their stock also goes through the warehouse)')
ON CONFLICT (setting_key) DO NOTHING;

INSERT INTO meta.schema_version (version, migration_file, description)
VALUES ('2.19', '270_reorder.sql', 'Reorder check: monthly retail sales, stock and planning inputs, data-quality list (replaces the 60-day availability view)');

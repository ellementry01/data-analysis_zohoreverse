-- =============================================================================
-- 300  Schema 2.22 (27 Nov 2026): Blinkit counts in the reorder forecast like Instamart (owner).
--  Blink Commerce Pvt. Ltd. (Blinkit, sale-or-return since 2.21) and the earlier per-order Blinkit bills (own feeder
--  locations Mumbai M10 / Pune P2, channel BLINKIT) now count in mart.v_reorder_sales_monthly, net of Blinkit's returns, the
--  same way Instamart does. Zepto (Kiranakart, arrangement ended) stays out.
-- =============================================================================

UPDATE meta.pipeline_setting
SET setting_value = 'B2B,EXPORT_DIRECT,EXPORT_VIA_DILEEP,#UNKNOWN,ZEPTO',
    description = 'Channels left out of the reorder sales: B2B orders to a business, exports, unknown channel, Zepto (arrangement ended). Blinkit counts like Instamart since 2.22. Owner, 18, 26 and 27 Nov 2026.',
    updated_at = CURRENT_TIMESTAMP
WHERE setting_key = 'reorder.excluded_channels'
  AND setting_value = 'B2B,EXPORT_DIRECT,EXPORT_VIA_DILEEP,#UNKNOWN,BLINKIT,ZEPTO';

INSERT INTO meta.schema_version (version, migration_file, description)
VALUES ('2.22', '300_reorder_blinkit.sql', 'Blinkit counts in the reorder sales like Instamart (owner, 27 Nov 2026); Zepto stays out')
ON CONFLICT (migration_file) DO NOTHING;

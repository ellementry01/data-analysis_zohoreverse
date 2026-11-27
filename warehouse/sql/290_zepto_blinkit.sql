-- =============================================================================
-- 290  Schema 2.21 (26 Nov 2026): Kiranakart is Zepto, Blinkit is Blink Commerce (owner's correction).
--  * Seeds (ref_partner_list, ref_channel_master, ref_location_master, ref_code_mapping): KIRANAKART TECHNOLOGIES PVT LTD and
--    its branches move to the new channel ZEPTO and consignment location CONSIGN_ZEPTO (both inactive: the arrangement has
--    ended; history kept). Blink Commerce Pvt. Ltd. (UNCLASSIFIED until now) becomes Blinkit's sale-or-return partner on
--    CONSIGN_BLINKIT; the Blinkit sell-out file is linked to it.
--  * The reorder forecast's scope does not change: Kiranakart's returns were left out as channel BLINKIT and Blink Commerce's
--    sales as #UNKNOWN; ZEPTO is added to reorder.excluded_channels so both stay out until the owner decides.
-- =============================================================================

UPDATE meta.pipeline_setting
SET setting_value = 'B2B,EXPORT_DIRECT,EXPORT_VIA_DILEEP,#UNKNOWN,BLINKIT,ZEPTO',
    description = 'Channels left out of the reorder sales: B2B orders to a business, exports, unknown channel, Blinkit and Zepto (sale-or-return credit notes; 2.21: Kiranakart is Zepto). Owner, 18 and 26 Nov 2026.',
    updated_at = CURRENT_TIMESTAMP
WHERE setting_key = 'reorder.excluded_channels'
  AND setting_value = 'B2B,EXPORT_DIRECT,EXPORT_VIA_DILEEP,#UNKNOWN,BLINKIT';

INSERT INTO meta.schema_version (version, migration_file, description)
VALUES ('2.21', '290_zepto_blinkit.sql', 'Kiranakart = Zepto (channel ZEPTO, CONSIGN_ZEPTO, inactive); Blink Commerce = Blinkit (sale-or-return, CONSIGN_BLINKIT); reorder scope unchanged (ZEPTO excluded)')
ON CONFLICT (migration_file) DO NOTHING;

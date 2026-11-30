-- =============================================================================
-- 320  Schema 2.24 (30 Nov 2026): Blinkit and Instamart portal downloads.
--  * The daily export now downloads Blinkit PartnersBiz (sales, stock on hand) and the Instamart Supply / Brand portals
--    (stock on hand, sales). loader.normalise_qc_portals turns them into the existing BLINKIT_SALES, BLINKIT_INVENTORY,
--    INSTAMART_SALES and INSTAMART_INVENTORY layouts, so no new tables are needed.
--  * Seeds add 14 Blinkit feeder warehouses and 3 Instamart facilities named in those files; Blinkit's Rajpura (R2)
--    warehouse is in Punjab, a state the list did not have yet.
-- =============================================================================

INSERT INTO ref.gst_state (gst_state_code, state_name) VALUES ('03', 'Punjab')
ON CONFLICT (gst_state_code) DO NOTHING;

INSERT INTO meta.schema_version (version, migration_file, description)
VALUES ('2.24', '320_qc_portals.sql', 'Blinkit / Instamart portal downloads (converted to the existing contracts); Punjab added for Blinkit Rajpura')
ON CONFLICT (migration_file) DO NOTHING;

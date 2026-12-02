-- =============================================================================
-- 380  Schema 2.30 (2 Dec 2026): franchise stock comes from the franchise stores' own ERP.
--  * Owner, 2 Dec 2026 (issue D-080): the stock of each franchise partner is the store's own stock count in the franchise
--    stores' Expand (server10; FRANCHISE_INVENTORY_SNAPSHOT, downloaded daily since 2.29), not the balance rebuilt from
--    our movements (which has no opening stock). New system of record FRANCHISE_ERP; the seeds give it to every franchise
--    consignment location (CONSIGN_FR_*). mart.v_stock_position_latest then takes these locations from the newest
--    franchise snapshot instead of the ledger; mart.v_stock_position_daily leaves them out (one snapshot day so far). The ledger and mart.v_franchise_stock_check stay as they are, to
--    show the difference.
--  * Seeds: FR006 SCW and FR011 RK Puram are closed RLS franchise stores (owner, 2 Dec 2026), each with its own location.
-- =============================================================================
ALTER TABLE ref.location_master DROP CONSTRAINT IF EXISTS location_master_inventory_system_of_record_check;
ALTER TABLE ref.location_master ADD CONSTRAINT location_master_inventory_system_of_record_check
    CHECK (inventory_system_of_record IN ('ERP','BLINKIT','INSTAMART','AMAZON','FRANCHISE_ERP','NONE'));

INSERT INTO meta.schema_version (version, migration_file, description)
VALUES ('2.30', '380_franchise_stock_of_record.sql', 'Franchise stock from the franchise stores'' own ERP (owner, D-080); FR006 SCW and FR011 RK Puram mapped')
ON CONFLICT (migration_file) DO NOTHING;

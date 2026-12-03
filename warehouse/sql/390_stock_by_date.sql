-- =============================================================================
-- 390  Schema 2.32 (3 Dec 2026): stock on any recorded stock day, by stock group.
--  * Owner, 3 Dec 2026: the Stock dashboard shows the stock date, lets a past stock day be picked (every recorded day:
--    month-ends since 31 Mar 2025 and the daily snapshots since 25 Nov 2026) and filters by stock group (Warehouse, Own
--    stores, Amazon FBA, Franchise stores, Shoppers Stop, Blinkit, Instamart) instead of single locations. Blinkit and
--    Instamart come from the platforms' own reports (owner's choice), shown as their own groups and never added to our
--    stock value. New view mart.v_stock_by_date (transform/sql/70_marts.sql); nothing else changes.
-- =============================================================================
INSERT INTO meta.schema_version (version, migration_file, description)
VALUES ('2.32', '390_stock_by_date.sql', 'mart.v_stock_by_date: stock on every recorded stock day by stock group (owner, 3 Dec 2026)')
ON CONFLICT (migration_file) DO NOTHING;

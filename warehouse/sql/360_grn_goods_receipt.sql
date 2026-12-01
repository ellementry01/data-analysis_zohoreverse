-- =============================================================================
-- 360  Schema 2.28 (1 Dec 2026): every GRN is a goods receipt; B2B client sheet.
--  * Owner, 1 Dec 2026 (issue D-089): when goods come back, the warehouse checks them (QC) and makes a GIR, then accounts
--    raises the credit note. A GRN has nothing to do with returns: it is made when stock we ordered is taken in. The
--    transform (40_ledger) therefore books every GRN as GOODS_RECEIPT, also when its PO's Document Remark says 'Return'
--    (86 GRNs, 6,041 units were booked as RETURN_INWARD before). Returns stay the ERP credit notes (fact_return_line).
--    Notes added to BR-013 and BR-031.
--  * Seeds: customers found in the owner's "B2B Client Sheet With Discount" (exact name match) are B2B_CUSTOMER with the
--    sheet's category as partner_group ('B2B - Gifting', 'B2B - Hotel', ...).
-- No table changes: this file records the version.
-- =============================================================================
INSERT INTO meta.schema_version (version, migration_file, description)
VALUES ('2.28', '360_grn_goods_receipt.sql', 'Every GRN is a goods receipt (owner, D-089); B2B client sheet categories in the partner list')
ON CONFLICT (migration_file) DO NOTHING;

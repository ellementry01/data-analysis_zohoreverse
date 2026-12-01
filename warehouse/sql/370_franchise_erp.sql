-- =============================================================================
-- 370  Schema 2.29 (1 Dec 2026): the franchise stores' own Expand (server10).
--  * Owner, 1 Dec 2026: the franchise stores run a separate Expand smERP (server10.expandoncloud.com) with their own sales,
--    returns and stock. The daily export downloads it with its own sign-in (expand-data-sync reports_franchise.json):
--      FRANCHISE_RETAIL_SALES        Retail Sales: each store's bills to its customers = franchise sell-out (D-006)
--      FRANCHISE_RETAIL_RETURN       Retail Sales Return: customer returns at the stores
--      FRANCHISE_INVENTORY_SNAPSHOT  Inventory Position At all Channels: each store's own stock count
--    Same reports, IDs and layouts as the main Expand (contracts copied from ERP_RETAIL_SALES / ERP_RETAIL_RETURN /
--    ERP_INVENTORY_SNAPSHOT and checked on the first real files, 1 Dec 2026).
--  * Stores are mapped to our franchise partners' consignment locations by the addresses in the owner's store status
--    sheet (2 Nov 2026), seeds ref.location_alias: e.g. FR003 HSR = RLS Enterprise Bangalore (HSR Layout), FR018 Noida =
--    Design Estate (Sector-104, Noida).
--  * The transform puts the sell-out (net of customer returns) in core.fact_partner_sellout, which takes the units out of
--    the partner's rebuilt stock (ledger); the stores' own count goes in core.fact_inventory_snapshot and is shown beside
--    the rebuilt balance in mart.v_franchise_stock_check (not used as our stock: the rebuilt balance has no opening stock).
-- =============================================================================
ALTER TABLE meta.source_registry DROP CONSTRAINT IF EXISTS source_registry_source_system_check;
ALTER TABLE meta.source_registry ADD CONSTRAINT source_registry_source_system_check
    CHECK (source_system IN ('ERP','WMS','BLINKIT','INSTAMART','PRODUCT_MASTER','AMAZON','FRANCHISE_ERP'));

INSERT INTO meta.source_registry (source_name, source_system, description, grain, load_type, natural_key, date_format, known_issues) VALUES
('FRANCHISE_RETAIL_SALES', 'FRANCHISE_ERP', 'Franchise stores'' Expand: Retail Sales register (each store''s bills to its customers = sell-out)',
 'One row per invoice line', 'TRANSACTIONAL', 'BILLNUM + PRODNUM + occurrence', 'Excel datetime cells',
 'Includes closed franchise stores; non-product lines (Packing, SHIPPING R, GIFT) carry no SKU'),
('FRANCHISE_RETAIL_RETURN', 'FRANCHISE_ERP', 'Franchise stores'' Expand: Retail Sales Return register (customer returns at the stores)',
 'One row per return line', 'TRANSACTIONAL', 'RETURNNUM + PRODNUM + occurrence', 'Excel datetime cells', NULL),
('FRANCHISE_INVENTORY_SNAPSHOT', 'FRANCHISE_ERP', 'Franchise stores'' Expand: Inventory Position At all Channels (each store''s own stock count)',
 'One row per SKU x store (after unpivot)', 'POINT_IN_TIME_SNAPSHOT', 'snapshot date + store + PRODNUM', 'Report header text M/D/YYYY',
 'The stores'' book stock; closed stores may still show stock')
ON CONFLICT (source_name) DO NOTHING;

CREATE TABLE IF NOT EXISTS raw.franchise_inventory_snapshot (
    batch_id           BIGINT  NOT NULL REFERENCES meta.load_batch (batch_id),
    source_row_number  INTEGER NOT NULL,
    source_col_number  INTEGER NOT NULL,
    prod_num                                 TEXT,
    prod_name                                TEXT,
    prod_type                                TEXT,
    prod_group                               TEXT,
    prod_category                            TEXT,
    prod_sub_category                        TEXT,
    unit                                     TEXT,
    location_header                          TEXT,
    qty                                      TEXT,
    active_mrp                               TEXT,
    PRIMARY KEY (batch_id, source_row_number, source_col_number)
);
COMMENT ON TABLE raw.franchise_inventory_snapshot IS 'As received from FRANCHISE_INVENTORY_SNAPSHOT. Contract: loader/contracts/FRANCHISE_INVENTORY_SNAPSHOT.json';
COMMENT ON COLUMN raw.franchise_inventory_snapshot.prod_num IS 'Source header: Prod Num';
COMMENT ON COLUMN raw.franchise_inventory_snapshot.prod_name IS 'Source header: Prod Name';
COMMENT ON COLUMN raw.franchise_inventory_snapshot.prod_type IS 'Source header: Prod Type';
COMMENT ON COLUMN raw.franchise_inventory_snapshot.prod_group IS 'Source header: Prod Group';
COMMENT ON COLUMN raw.franchise_inventory_snapshot.prod_category IS 'Source header: Prod Category';
COMMENT ON COLUMN raw.franchise_inventory_snapshot.prod_sub_category IS 'Source header: Prod Sub Category';
COMMENT ON COLUMN raw.franchise_inventory_snapshot.unit IS 'Source header: Unit';
COMMENT ON COLUMN raw.franchise_inventory_snapshot.location_header IS 'Source header: (location block header)';
COMMENT ON COLUMN raw.franchise_inventory_snapshot.qty IS 'Source header: (location quantity)';
COMMENT ON COLUMN raw.franchise_inventory_snapshot.active_mrp IS 'Source header: (location Active MRP)';

CREATE TABLE IF NOT EXISTS raw.franchise_retail_return (
    batch_id           BIGINT  NOT NULL REFERENCES meta.load_batch (batch_id),
    source_row_number  INTEGER NOT NULL,
    returnnum                                TEXT,
    returndate                               TEXT,
    billnum                                  TEXT,
    billdate                                 TEXT,
    docrefnum                                TEXT,
    docrefdate                               TEXT,
    contactname                              TEXT,
    loyaltycontactname                       TEXT,
    loyaltycontactbilladdress                TEXT,
    docdestcontactaddressstatecode           TEXT,
    merchant                                 TEXT,
    paygateway                               TEXT,
    ordertype                                TEXT,
    awb                                      TEXT,
    courier                                  TEXT,
    gstn                                     TEXT,
    docamount                                TEXT,
    docgrossamount                           TEXT,
    docotherchargetotal                      TEXT,
    prodnum                                  TEXT,
    prodname                                 TEXT,
    prodhsncode                              TEXT,
    uomname                                  TEXT,
    prodcontactqty                           TEXT,
    prodcontactrate                          TEXT,
    proddiscpercentage                       TEXT,
    proddisc                                 TEXT,
    proddocvalue                             TEXT,
    prodotherchargeamount                    TEXT,
    otherchargepercentage                    TEXT,
    igstamount                               TEXT,
    otherchargepercentage1                   TEXT,
    cgstamount                               TEXT,
    otherchargepercentage2                   TEXT,
    sgstamount                               TEXT,
    prodassessablevalue                      TEXT,
    starttime                                TEXT,
    endtime                                  TEXT,
    docirn                                   TEXT,
    docackno                                 TEXT,
    docackdate                               TEXT,
    PRIMARY KEY (batch_id, source_row_number)
);
COMMENT ON TABLE raw.franchise_retail_return IS 'As received from FRANCHISE_RETAIL_RETURN. Contract: loader/contracts/FRANCHISE_RETAIL_RETURN.json';
COMMENT ON COLUMN raw.franchise_retail_return.returnnum IS 'Source header: RETURNNUM';
COMMENT ON COLUMN raw.franchise_retail_return.returndate IS 'Source header: RETURNDATE';
COMMENT ON COLUMN raw.franchise_retail_return.billnum IS 'Source header: BILLNUM';
COMMENT ON COLUMN raw.franchise_retail_return.billdate IS 'Source header: BILLDATE';
COMMENT ON COLUMN raw.franchise_retail_return.docrefnum IS 'Source header: DOCREFNUM';
COMMENT ON COLUMN raw.franchise_retail_return.docrefdate IS 'Source header: DOCREFDATE';
COMMENT ON COLUMN raw.franchise_retail_return.contactname IS 'Source header: CONTACTNAME';
COMMENT ON COLUMN raw.franchise_retail_return.loyaltycontactname IS 'Source header: LOYALTYCONTACTNAME';
COMMENT ON COLUMN raw.franchise_retail_return.loyaltycontactbilladdress IS 'Source header: LOYALTYCONTACTBILLADDRESS';
COMMENT ON COLUMN raw.franchise_retail_return.docdestcontactaddressstatecode IS 'Source header: DOCDESTCONTACTADDRESSSTATECODE';
COMMENT ON COLUMN raw.franchise_retail_return.merchant IS 'Source header: MERCHANT';
COMMENT ON COLUMN raw.franchise_retail_return.paygateway IS 'Source header: PAYGATEWAY';
COMMENT ON COLUMN raw.franchise_retail_return.ordertype IS 'Source header: ORDERTYPE';
COMMENT ON COLUMN raw.franchise_retail_return.awb IS 'Source header: AWB';
COMMENT ON COLUMN raw.franchise_retail_return.courier IS 'Source header: COURIER';
COMMENT ON COLUMN raw.franchise_retail_return.gstn IS 'Source header: GSTN';
COMMENT ON COLUMN raw.franchise_retail_return.docamount IS 'Source header: DOCAMOUNT';
COMMENT ON COLUMN raw.franchise_retail_return.docgrossamount IS 'Source header: DOCGROSSAMOUNT';
COMMENT ON COLUMN raw.franchise_retail_return.docotherchargetotal IS 'Source header: DOCOTHERCHARGETOTAL';
COMMENT ON COLUMN raw.franchise_retail_return.prodnum IS 'Source header: PRODNUM';
COMMENT ON COLUMN raw.franchise_retail_return.prodname IS 'Source header: PRODNAME';
COMMENT ON COLUMN raw.franchise_retail_return.prodhsncode IS 'Source header: PRODHSNCODE';
COMMENT ON COLUMN raw.franchise_retail_return.uomname IS 'Source header: UOMNAME';
COMMENT ON COLUMN raw.franchise_retail_return.prodcontactqty IS 'Source header: PRODCONTACTQTY';
COMMENT ON COLUMN raw.franchise_retail_return.prodcontactrate IS 'Source header: PRODCONTACTRATE';
COMMENT ON COLUMN raw.franchise_retail_return.proddiscpercentage IS 'Source header: PRODDISCPERCENTAGE';
COMMENT ON COLUMN raw.franchise_retail_return.proddisc IS 'Source header: PRODDISC';
COMMENT ON COLUMN raw.franchise_retail_return.proddocvalue IS 'Source header: PRODDOCVALUE';
COMMENT ON COLUMN raw.franchise_retail_return.prodotherchargeamount IS 'Source header: PRODOTHERCHARGEAMOUNT';
COMMENT ON COLUMN raw.franchise_retail_return.otherchargepercentage IS 'Source header: OTHERCHARGEPERCENTAGE';
COMMENT ON COLUMN raw.franchise_retail_return.igstamount IS 'Source header: IGSTAMOUNT';
COMMENT ON COLUMN raw.franchise_retail_return.otherchargepercentage1 IS 'Source header: OTHERCHARGEPERCENTAGE1';
COMMENT ON COLUMN raw.franchise_retail_return.cgstamount IS 'Source header: CGSTAMOUNT';
COMMENT ON COLUMN raw.franchise_retail_return.otherchargepercentage2 IS 'Source header: OTHERCHARGEPERCENTAGE2';
COMMENT ON COLUMN raw.franchise_retail_return.sgstamount IS 'Source header: SGSTAMOUNT';
COMMENT ON COLUMN raw.franchise_retail_return.prodassessablevalue IS 'Source header: PRODASSESSABLEVALUE';
COMMENT ON COLUMN raw.franchise_retail_return.starttime IS 'Source header: STARTTIME';
COMMENT ON COLUMN raw.franchise_retail_return.endtime IS 'Source header: ENDTIME';
COMMENT ON COLUMN raw.franchise_retail_return.docirn IS 'Source header: DOCIRN';
COMMENT ON COLUMN raw.franchise_retail_return.docackno IS 'Source header: DOCACKNO';
COMMENT ON COLUMN raw.franchise_retail_return.docackdate IS 'Source header: DOCACKDATE';

CREATE TABLE IF NOT EXISTS raw.franchise_retail_sales (
    batch_id           BIGINT  NOT NULL REFERENCES meta.load_batch (batch_id),
    source_row_number  INTEGER NOT NULL,
    channelname                              TEXT,
    billnum                                  TEXT,
    billdate                                 TEXT,
    doccreateddate                           TEXT,
    docrefnum                                TEXT,
    docrefdate                               TEXT,
    order_number                             TEXT,
    order_date                               TEXT,
    contactname                              TEXT,
    loyaltycontactname                       TEXT,
    representative                           TEXT,
    gender                                   TEXT,
    contactagegroupname                      TEXT,
    loyaltycontactphone                      TEXT,
    docdestcontactaddressstatecode           TEXT,
    merchant                                 TEXT,
    paymentgetway                            TEXT,
    awb                                      TEXT,
    payment_mode_account                     TEXT,
    courier                                  TEXT,
    gstn                                     TEXT,
    prodnum                                  TEXT,
    prodname                                 TEXT,
    prodhsncode                              TEXT,
    uomname                                  TEXT,
    prodcontactqty                           TEXT,
    prodcontactrate                          TEXT,
    mrp                                      TEXT,
    prodmrp                                  TEXT,
    prodbeforedisc                           TEXT,
    schemename                               TEXT,
    proddiscpercentage                       TEXT,
    proddisc                                 TEXT,
    prodfamilyname                           TEXT,
    prodcategoryname                         TEXT,
    proddocvalue                             TEXT,
    servicecharge                            TEXT,
    prodotherchargeamount                    TEXT,
    igst_percentage                          TEXT,
    igst_amount                              TEXT,
    cgst_percentage                          TEXT,
    cgst_amount                              TEXT,
    sgst_percentage                          TEXT,
    sgst_amount                              TEXT,
    cess_amount                              TEXT,
    prodassessablevalue                      TEXT,
    remarks                                  TEXT,
    loyaltycontactbilladdress                TEXT,
    bill_to_city                             TEXT,
    billing_pincode                          TEXT,
    ship_to_name                             TEXT,
    shipaddreess                             TEXT,
    ship_to_phoneno                          TEXT,
    ship_to_email                            TEXT,
    ship_to_city                             TEXT,
    shipping_pincode                         TEXT,
    docamount                                TEXT,
    cr_number                                TEXT,
    cr_amount                                TEXT,
    docsourcename                            TEXT,
    couponcode                               TEXT,
    packing_material_qty                     TEXT,
    cost_rate                                TEXT,
    notes                                    TEXT,
    product_group                            TEXT,
    start_time                               TEXT,
    end_time                                 TEXT,
    retailordernum                           TEXT,
    retailorderdate                          TEXT,
    prodschemecode                           TEXT,
    docirn                                   TEXT,
    docackno                                 TEXT,
    docackdate                               TEXT,
    ewbnum                                   TEXT,
    ewbdate                                  TEXT,
    PRIMARY KEY (batch_id, source_row_number)
);
COMMENT ON TABLE raw.franchise_retail_sales IS 'As received from FRANCHISE_RETAIL_SALES. Contract: loader/contracts/FRANCHISE_RETAIL_SALES.json';
COMMENT ON COLUMN raw.franchise_retail_sales.channelname IS 'Source header: CHANNELNAME';
COMMENT ON COLUMN raw.franchise_retail_sales.billnum IS 'Source header: BILLNUM';
COMMENT ON COLUMN raw.franchise_retail_sales.billdate IS 'Source header: BILLDATE';
COMMENT ON COLUMN raw.franchise_retail_sales.doccreateddate IS 'Source header: DOCCREATEDDATE';
COMMENT ON COLUMN raw.franchise_retail_sales.docrefnum IS 'Source header: DOCREFNUM';
COMMENT ON COLUMN raw.franchise_retail_sales.docrefdate IS 'Source header: DOCREFDATE';
COMMENT ON COLUMN raw.franchise_retail_sales.order_number IS 'Source header: ORDER NUMBER';
COMMENT ON COLUMN raw.franchise_retail_sales.order_date IS 'Source header: ORDER DATE';
COMMENT ON COLUMN raw.franchise_retail_sales.contactname IS 'Source header: CONTACTNAME';
COMMENT ON COLUMN raw.franchise_retail_sales.loyaltycontactname IS 'Source header: LOYALTYCONTACTNAME';
COMMENT ON COLUMN raw.franchise_retail_sales.representative IS 'Source header: REPRESENTATIVE';
COMMENT ON COLUMN raw.franchise_retail_sales.gender IS 'Source header: GENDER';
COMMENT ON COLUMN raw.franchise_retail_sales.contactagegroupname IS 'Source header: CONTACTAGEGROUPNAME';
COMMENT ON COLUMN raw.franchise_retail_sales.loyaltycontactphone IS 'Source header: LoyaltyContactPhone';
COMMENT ON COLUMN raw.franchise_retail_sales.docdestcontactaddressstatecode IS 'Source header: DOCDESTCONTACTADDRESSSTATECODE';
COMMENT ON COLUMN raw.franchise_retail_sales.merchant IS 'Source header: MERCHANT';
COMMENT ON COLUMN raw.franchise_retail_sales.paymentgetway IS 'Source header: PAYMENTGETWAY';
COMMENT ON COLUMN raw.franchise_retail_sales.awb IS 'Source header: AWB';
COMMENT ON COLUMN raw.franchise_retail_sales.payment_mode_account IS 'Source header: Payment mode/Account';
COMMENT ON COLUMN raw.franchise_retail_sales.courier IS 'Source header: COURIER';
COMMENT ON COLUMN raw.franchise_retail_sales.gstn IS 'Source header: GSTN';
COMMENT ON COLUMN raw.franchise_retail_sales.prodnum IS 'Source header: PRODNUM';
COMMENT ON COLUMN raw.franchise_retail_sales.prodname IS 'Source header: PRODNAME';
COMMENT ON COLUMN raw.franchise_retail_sales.prodhsncode IS 'Source header: PRODHSNCODE';
COMMENT ON COLUMN raw.franchise_retail_sales.uomname IS 'Source header: UOMNAME';
COMMENT ON COLUMN raw.franchise_retail_sales.prodcontactqty IS 'Source header: PRODCONTACTQTY';
COMMENT ON COLUMN raw.franchise_retail_sales.prodcontactrate IS 'Source header: PRODCONTACTRATE';
COMMENT ON COLUMN raw.franchise_retail_sales.mrp IS 'Source header: MRP';
COMMENT ON COLUMN raw.franchise_retail_sales.prodmrp IS 'Source header: PRODMRP';
COMMENT ON COLUMN raw.franchise_retail_sales.prodbeforedisc IS 'Source header: PRODBEFOREDISC';
COMMENT ON COLUMN raw.franchise_retail_sales.schemename IS 'Source header: SCHEMENAME';
COMMENT ON COLUMN raw.franchise_retail_sales.proddiscpercentage IS 'Source header: PRODDISCPERCENTAGE';
COMMENT ON COLUMN raw.franchise_retail_sales.proddisc IS 'Source header: PRODDISC';
COMMENT ON COLUMN raw.franchise_retail_sales.prodfamilyname IS 'Source header: PRODFAMILYNAME';
COMMENT ON COLUMN raw.franchise_retail_sales.prodcategoryname IS 'Source header: PRODCATEGORYNAME';
COMMENT ON COLUMN raw.franchise_retail_sales.proddocvalue IS 'Source header: PRODDOCVALUE';
COMMENT ON COLUMN raw.franchise_retail_sales.servicecharge IS 'Source header: SERVICECHARGE';
COMMENT ON COLUMN raw.franchise_retail_sales.prodotherchargeamount IS 'Source header: PRODOTHERCHARGEAMOUNT';
COMMENT ON COLUMN raw.franchise_retail_sales.igst_percentage IS 'Source header: IGST Percentage';
COMMENT ON COLUMN raw.franchise_retail_sales.igst_amount IS 'Source header: IGST Amount';
COMMENT ON COLUMN raw.franchise_retail_sales.cgst_percentage IS 'Source header: CGST Percentage';
COMMENT ON COLUMN raw.franchise_retail_sales.cgst_amount IS 'Source header: CGST Amount';
COMMENT ON COLUMN raw.franchise_retail_sales.sgst_percentage IS 'Source header: SGST Percentage';
COMMENT ON COLUMN raw.franchise_retail_sales.sgst_amount IS 'Source header: SGST Amount';
COMMENT ON COLUMN raw.franchise_retail_sales.cess_amount IS 'Source header: CESS Amount';
COMMENT ON COLUMN raw.franchise_retail_sales.prodassessablevalue IS 'Source header: PRODASSESSABLEVALUE';
COMMENT ON COLUMN raw.franchise_retail_sales.remarks IS 'Source header: Remarks';
COMMENT ON COLUMN raw.franchise_retail_sales.loyaltycontactbilladdress IS 'Source header: LOYALTYCONTACTBILLADDRESS';
COMMENT ON COLUMN raw.franchise_retail_sales.bill_to_city IS 'Source header: Bill To City';
COMMENT ON COLUMN raw.franchise_retail_sales.billing_pincode IS 'Source header: BILLING PINCODE';
COMMENT ON COLUMN raw.franchise_retail_sales.ship_to_name IS 'Source header: Ship To Name';
COMMENT ON COLUMN raw.franchise_retail_sales.shipaddreess IS 'Source header: SHIPADDREESS';
COMMENT ON COLUMN raw.franchise_retail_sales.ship_to_phoneno IS 'Source header: Ship To PhoneNo';
COMMENT ON COLUMN raw.franchise_retail_sales.ship_to_email IS 'Source header: Ship To Email';
COMMENT ON COLUMN raw.franchise_retail_sales.ship_to_city IS 'Source header: Ship To City';
COMMENT ON COLUMN raw.franchise_retail_sales.shipping_pincode IS 'Source header: SHIPPING PINCODE';
COMMENT ON COLUMN raw.franchise_retail_sales.docamount IS 'Source header: DOCAMOUNT';
COMMENT ON COLUMN raw.franchise_retail_sales.cr_number IS 'Source header: Cr.Number';
COMMENT ON COLUMN raw.franchise_retail_sales.cr_amount IS 'Source header: Cr.Amount';
COMMENT ON COLUMN raw.franchise_retail_sales.docsourcename IS 'Source header: DOCSOURCENAME';
COMMENT ON COLUMN raw.franchise_retail_sales.couponcode IS 'Source header: CouponCode';
COMMENT ON COLUMN raw.franchise_retail_sales.packing_material_qty IS 'Source header: Packing Material Qty';
COMMENT ON COLUMN raw.franchise_retail_sales.cost_rate IS 'Source header: Cost Rate';
COMMENT ON COLUMN raw.franchise_retail_sales.notes IS 'Source header: Notes';
COMMENT ON COLUMN raw.franchise_retail_sales.product_group IS 'Source header: Product Group';
COMMENT ON COLUMN raw.franchise_retail_sales.start_time IS 'Source header: Start Time';
COMMENT ON COLUMN raw.franchise_retail_sales.end_time IS 'Source header: End Time';
COMMENT ON COLUMN raw.franchise_retail_sales.retailordernum IS 'Source header: RETAILORDERNUM';
COMMENT ON COLUMN raw.franchise_retail_sales.retailorderdate IS 'Source header: RETAILORDERDATE';
COMMENT ON COLUMN raw.franchise_retail_sales.prodschemecode IS 'Source header: PRODSCHEMECODE';
COMMENT ON COLUMN raw.franchise_retail_sales.docirn IS 'Source header: DOCIRN';
COMMENT ON COLUMN raw.franchise_retail_sales.docackno IS 'Source header: DOCACKNO';
COMMENT ON COLUMN raw.franchise_retail_sales.docackdate IS 'Source header: DOCACKDATE';
COMMENT ON COLUMN raw.franchise_retail_sales.ewbnum IS 'Source header: EWBNUM';
COMMENT ON COLUMN raw.franchise_retail_sales.ewbdate IS 'Source header: EWBDATE';

-- Franchise sell-out lands in core.fact_partner_sellout beside Blinkit / Instamart; customer returns at the stores get their
-- own column (rows of source FRANCHISE_RETAIL_RETURN carry units_returned, units_sold 0).
ALTER TABLE core.fact_partner_sellout DROP CONSTRAINT IF EXISTS fact_partner_sellout_source_name_check;
ALTER TABLE core.fact_partner_sellout ADD CONSTRAINT fact_partner_sellout_source_name_check
    CHECK (source_name IN ('BLINKIT_SALES','INSTAMART_SALES','FRANCHISE_RETAIL_SALES','FRANCHISE_RETAIL_RETURN'));
ALTER TABLE core.fact_partner_sellout ADD COLUMN IF NOT EXISTS units_returned NUMERIC(14,3) NOT NULL DEFAULT 0
    CHECK (units_returned >= 0);
-- The stores' own stock count lands in core.fact_inventory_snapshot (never in the stock views: see 70_marts).
ALTER TABLE core.fact_inventory_snapshot DROP CONSTRAINT IF EXISTS fact_inventory_snapshot_source_name_check;
ALTER TABLE core.fact_inventory_snapshot ADD CONSTRAINT fact_inventory_snapshot_source_name_check
    CHECK (source_name IN ('ERP_INVENTORY_SNAPSHOT','BLINKIT_INVENTORY','INSTAMART_INVENTORY','FRANCHISE_INVENTORY_SNAPSHOT'));
COMMENT ON COLUMN core.fact_partner_sellout.units_returned IS
    'Units customers brought back to the partner (franchise stores'' Retail Sales Return, 2.29); 0 for the platforms';

INSERT INTO meta.schema_version (version, migration_file, description)
VALUES ('2.29', '370_franchise_erp.sql', 'Franchise stores'' Expand: sell-out, customer returns and store stock (FRANCHISE_* sources)')
ON CONFLICT (migration_file) DO NOTHING;

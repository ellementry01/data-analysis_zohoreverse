-- =============================================================================
-- 280  Schema 2.20 (25 Nov 2026): the daily Expand export's collected reports become sources, and the period follows the data.
--  * Five Dynamic Reports get loader contracts and raw tables (exact layouts verified on the files of 25 Nov 2026):
--    ERP_STOCK_LISTING (310), ERP_GOODS_IN_TRANSIT (268), ERP_PURCHASE_GRN (278), ERP_ISSUE_TO_CHANNEL (220),
--    ERP_RECEIPT_FROM_CHANNEL (402). The raw tables below are the same as in 070_raw_tables.sql (generated), created here
--    with IF NOT EXISTS for an existing warehouse.
--  * Stock Listing and Goods InTransit go on into core (owner, 25 Nov 2026):
--      core.fact_stock_status: company-wide stock per product and day (the report is run Consolidated, all channels). The
--      reorder page takes blocked stock = unusable + allocated from it.
--      core.fact_goods_in_transit: issue documents not yet received, with where they are going (from Issue to Channel).
--      Shown, not counted as Bagru stock: on 25 Nov all of it was leaving Bagru for FBA and stores.
--  * Pending PO in Expand's own layout (ERP_PENDING_PO) feeds the open POs next to the hand-edited ERP_PURCHASE_ORDER files.
--    Product Master List in Expand's own layout (ERP_PRODUCT_MASTER_LIST) is loaded raw only.
--  * Issue to Channel, Receipt from Channel and Purchase GRN are loaded raw only, to be compared with the stock-transfer and
--    GRN-register sources before they replace anything (a later round).
--  * prototype_period_end = 'yesterday': each transform run keeps business dates up to the day before it runs (India time),
--    so the daily export reaches the dashboards. Stock snapshots dated the day after the period end are kept too: the 07:07
--    export's stock is the previous day's closing stock.
-- =============================================================================

INSERT INTO meta.source_registry (source_name, source_system, description, grain, load_type, natural_key, date_format, known_issues) VALUES
('ERP_STOCK_LISTING', 'ERP', 'Expand Dynamic Report 310 Stock Listing Details (Consolidated, all channels), pictures removed by the export',
 'One row per product (company-wide)', 'POINT_IN_TIME_SNAPSHOT', 'Product Num', 'n/a (as-of = the day it was exported)',
 'Company-wide, not per location. QTYINHAND equals the Inventory Position total; Usable Stock is lower (meaning of the difference not confirmed)'),
('ERP_GOODS_IN_TRANSIT', 'ERP', 'Expand Dynamic Report 268 Goods InTransit: issued stock not yet received',
 'One row per issue document x product', 'POINT_IN_TIME_SNAPSHOT', 'DOCNUM + PRODNUM', 'n/a (as-of = the day it was exported)',
 'No date, origin or destination in the report: the destination comes from Issue to Channel by DOCNUM (9 of 14 found on 25 Nov 2026)'),
('ERP_PURCHASE_GRN', 'ERP', 'Expand Dynamic Report 278 Purchase Goods Receipt Note: PO lines with their goods-in notes',
 'One row per PO line x goods-in note', 'TRANSACTIONAL', 'PO Num + Prod Num + GIN Num', 'Excel datetime cells',
 'Loaded raw only; GIN Date empty on lines not yet received; Supp Inv Date sometimes holds several dd/mm/yyyy dates'),
('ERP_ISSUE_TO_CHANNEL', 'ERP', 'Expand Dynamic Report 220 Issue to Channel Report: stock sent from one channel to another',
 'One row per issue document x product x bin', 'TRANSACTIONAL', 'DOCNUM + PRODNUM + BINNUM', 'Excel datetime cells',
 'Loaded raw only, to be compared with ERP_STOCK_TRANSFER_OUT; ISSUEDFROMCHANNEL is empty'),
('ERP_RECEIPT_FROM_CHANNEL', 'ERP', 'Expand Dynamic Report 402 Receipt from Channel: receipts of issued stock (REFNO = the issue document)',
 'One row per receipt document x product x bin/scan', 'TRANSACTIONAL', 'DOCNUM + PRODNUM + BINNUM', 'Excel datetime cells',
 'Loaded raw only, to be compared with ERP_STOCK_TRANSFER_IN; about 145 rows per document'),
('ERP_PENDING_PO', 'ERP', 'Expand Dynamic Report 31 Pending Purchase Order, raw layout (ERP_PURCHASE_ORDER is the hand-edited layout)',
 'One row per PO line', 'STATE_SNAPSHOT', 'DOCNUM + PRODNUM', 'Excel datetime cells',
 'No Document Remark: the type comes from earlier exports of the PO, else the supplier''s POs, else PURCHASE (BR-031)'),
('ERP_PRODUCT_MASTER_LIST', 'ERP', 'Expand Dynamic Report 18 Product Master List, raw layout (ERP_ITEM_MASTER is the hand-made one-row-per-SKU file)',
 'One row per SKU x price version (with repeats)', 'MASTER', 'SKU No + MRP + COST', 'n/a',
 'Loaded raw only: which price row is current is not known yet (the hand-made file''s choice matches no simple rule)')
ON CONFLICT (source_name) DO NOTHING;

-- ERP_STOCK_LISTING
CREATE TABLE IF NOT EXISTS raw.erp_stock_listing (
    batch_id           BIGINT  NOT NULL REFERENCES meta.load_batch (batch_id),
    source_row_number  INTEGER NOT NULL,
    attachphypathimage10                     TEXT,
    product_num                              TEXT,
    product_name                             TEXT,
    product_type                             TEXT,
    product_brand                            TEXT,
    product_group                            TEXT,
    product_category                         TEXT,
    product_sub_category                     TEXT,
    product_color                            TEXT,
    product_description                      TEXT,
    product_hsn                              TEXT,
    product_dimension_l_x_w_x_h              TEXT,
    product_net_weight                       TEXT,
    product_gross_weight                     TEXT,
    weight_uom                               TEXT,
    stock_valuation_price                    TEXT,
    usable_stock                             TEXT,
    unusable_stock                           TEXT,
    allocated_stock                          TEXT,
    stock_available_to_allocate              TEXT,
    product_uom                              TEXT,
    product_udf1                             TEXT,
    product_udf2                             TEXT,
    product_udf3                             TEXT,
    product_udf4                             TEXT,
    product_udf5                             TEXT,
    product_udf6                             TEXT,
    product_udf7                             TEXT,
    product_udf8                             TEXT,
    productstocklevel                        TEXT,
    itembatchnum                             TEXT,
    itemstockqty                             TEXT,
    itemcolor                                TEXT,
    itemsize                                 TEXT,
    prodconditionname                        TEXT,
    prodfitname                              TEXT,
    itemudf1                                 TEXT,
    itemudf2                                 TEXT,
    itemudf3                                 TEXT,
    itemudf4                                 TEXT,
    itemudf5                                 TEXT,
    itemudf6                                 TEXT,
    itemudf7                                 TEXT,
    itemudf8                                 TEXT,
    item_weight                              TEXT,
    totalporeceivable                        TEXT,
    allocatedfrompo                          TEXT,
    availabletoallocatefrompo                TEXT,
    prodreorderlevel                         TEXT,
    storeqty                                 TEXT,
    marketplaceallocationqty                 TEXT,
    actualbalanceqty                         TEXT,
    retailsalespricesp                       TEXT,
    productsize                              TEXT,
    qtyinhand                                TEXT,
    closevalue                               TEXT,
    avgrate                                  TEXT,
    PRIMARY KEY (batch_id, source_row_number)
);
COMMENT ON TABLE raw.erp_stock_listing IS 'As received from ERP_STOCK_LISTING. Contract: loader/contracts/ERP_STOCK_LISTING.json';
COMMENT ON COLUMN raw.erp_stock_listing.attachphypathimage10 IS 'Source header: ATTACHPHYPATHIMAGE10';
COMMENT ON COLUMN raw.erp_stock_listing.product_num IS 'Source header: Product Num';
COMMENT ON COLUMN raw.erp_stock_listing.product_name IS 'Source header: Product Name';
COMMENT ON COLUMN raw.erp_stock_listing.product_type IS 'Source header: Product Type';
COMMENT ON COLUMN raw.erp_stock_listing.product_brand IS 'Source header: Product Brand';
COMMENT ON COLUMN raw.erp_stock_listing.product_group IS 'Source header: Product Group';
COMMENT ON COLUMN raw.erp_stock_listing.product_category IS 'Source header: Product Category';
COMMENT ON COLUMN raw.erp_stock_listing.product_sub_category IS 'Source header: Product Sub Category';
COMMENT ON COLUMN raw.erp_stock_listing.product_color IS 'Source header: Product Color';
COMMENT ON COLUMN raw.erp_stock_listing.product_description IS 'Source header: Product Description';
COMMENT ON COLUMN raw.erp_stock_listing.product_hsn IS 'Source header: Product HSN';
COMMENT ON COLUMN raw.erp_stock_listing.product_dimension_l_x_w_x_h IS 'Source header: Product Dimension (L x W x H)';
COMMENT ON COLUMN raw.erp_stock_listing.product_net_weight IS 'Source header: Product Net Weight';
COMMENT ON COLUMN raw.erp_stock_listing.product_gross_weight IS 'Source header: Product Gross Weight';
COMMENT ON COLUMN raw.erp_stock_listing.weight_uom IS 'Source header: Weight UOM';
COMMENT ON COLUMN raw.erp_stock_listing.stock_valuation_price IS 'Source header: Stock Valuation Price';
COMMENT ON COLUMN raw.erp_stock_listing.usable_stock IS 'Source header: Usable Stock';
COMMENT ON COLUMN raw.erp_stock_listing.unusable_stock IS 'Source header: Unusable Stock';
COMMENT ON COLUMN raw.erp_stock_listing.allocated_stock IS 'Source header: Allocated Stock';
COMMENT ON COLUMN raw.erp_stock_listing.stock_available_to_allocate IS 'Source header: Stock Available to Allocate';
COMMENT ON COLUMN raw.erp_stock_listing.product_uom IS 'Source header: Product UOM';
COMMENT ON COLUMN raw.erp_stock_listing.product_udf1 IS 'Source header: Product UDF1';
COMMENT ON COLUMN raw.erp_stock_listing.product_udf2 IS 'Source header: Product UDF2';
COMMENT ON COLUMN raw.erp_stock_listing.product_udf3 IS 'Source header: Product UDF3';
COMMENT ON COLUMN raw.erp_stock_listing.product_udf4 IS 'Source header: Product UDF4';
COMMENT ON COLUMN raw.erp_stock_listing.product_udf5 IS 'Source header: Product UDF5';
COMMENT ON COLUMN raw.erp_stock_listing.product_udf6 IS 'Source header: Product UDF6';
COMMENT ON COLUMN raw.erp_stock_listing.product_udf7 IS 'Source header: Product UDF7';
COMMENT ON COLUMN raw.erp_stock_listing.product_udf8 IS 'Source header: Product UDF8';
COMMENT ON COLUMN raw.erp_stock_listing.productstocklevel IS 'Source header: Productstocklevel';
COMMENT ON COLUMN raw.erp_stock_listing.itembatchnum IS 'Source header: ITEMBATCHNUM';
COMMENT ON COLUMN raw.erp_stock_listing.itemstockqty IS 'Source header: ITEMSTOCKQTY';
COMMENT ON COLUMN raw.erp_stock_listing.itemcolor IS 'Source header: ITEMCOLOR';
COMMENT ON COLUMN raw.erp_stock_listing.itemsize IS 'Source header: ITEMSIZE';
COMMENT ON COLUMN raw.erp_stock_listing.prodconditionname IS 'Source header: PRODCONDITIONNAME';
COMMENT ON COLUMN raw.erp_stock_listing.prodfitname IS 'Source header: PRODFITNAME';
COMMENT ON COLUMN raw.erp_stock_listing.itemudf1 IS 'Source header: ITEMUDF1';
COMMENT ON COLUMN raw.erp_stock_listing.itemudf2 IS 'Source header: ITEMUDF2';
COMMENT ON COLUMN raw.erp_stock_listing.itemudf3 IS 'Source header: ITEMUDF3';
COMMENT ON COLUMN raw.erp_stock_listing.itemudf4 IS 'Source header: ITEMUDF4';
COMMENT ON COLUMN raw.erp_stock_listing.itemudf5 IS 'Source header: ITEMUDF5';
COMMENT ON COLUMN raw.erp_stock_listing.itemudf6 IS 'Source header: ITEMUDF6';
COMMENT ON COLUMN raw.erp_stock_listing.itemudf7 IS 'Source header: ITEMUDF7';
COMMENT ON COLUMN raw.erp_stock_listing.itemudf8 IS 'Source header: ITEMUDF8';
COMMENT ON COLUMN raw.erp_stock_listing.item_weight IS 'Source header: Item Weight';
COMMENT ON COLUMN raw.erp_stock_listing.totalporeceivable IS 'Source header: TOTALPORECEIVABLE';
COMMENT ON COLUMN raw.erp_stock_listing.allocatedfrompo IS 'Source header: ALLOCATEDFROMPO';
COMMENT ON COLUMN raw.erp_stock_listing.availabletoallocatefrompo IS 'Source header: AVAILABLETOALLOCATEFROMPO';
COMMENT ON COLUMN raw.erp_stock_listing.prodreorderlevel IS 'Source header: PRODREORDERLEVEL';
COMMENT ON COLUMN raw.erp_stock_listing.storeqty IS 'Source header: STOREQTY';
COMMENT ON COLUMN raw.erp_stock_listing.marketplaceallocationqty IS 'Source header: MARKETPLACEALLOCATIONQTY';
COMMENT ON COLUMN raw.erp_stock_listing.actualbalanceqty IS 'Source header: ACTUALBALANCEQTY';
COMMENT ON COLUMN raw.erp_stock_listing.retailsalespricesp IS 'Source header: RETAILSALESPRICESP';
COMMENT ON COLUMN raw.erp_stock_listing.productsize IS 'Source header: PRODUCTSIZE';
COMMENT ON COLUMN raw.erp_stock_listing.qtyinhand IS 'Source header: QTYINHAND';
COMMENT ON COLUMN raw.erp_stock_listing.closevalue IS 'Source header: CLOSEVALUE';
COMMENT ON COLUMN raw.erp_stock_listing.avgrate IS 'Source header: AVGRATE';

-- ERP_GOODS_IN_TRANSIT
CREATE TABLE IF NOT EXISTS raw.erp_goods_in_transit (
    batch_id           BIGINT  NOT NULL REFERENCES meta.load_batch (batch_id),
    source_row_number  INTEGER NOT NULL,
    docnum                                   TEXT,
    prodnum                                  TEXT,
    prodname                                 TEXT,
    productqty                               TEXT,
    productvalues                            TEXT,
    PRIMARY KEY (batch_id, source_row_number)
);
COMMENT ON TABLE raw.erp_goods_in_transit IS 'As received from ERP_GOODS_IN_TRANSIT. Contract: loader/contracts/ERP_GOODS_IN_TRANSIT.json';
COMMENT ON COLUMN raw.erp_goods_in_transit.docnum IS 'Source header: DOCNUM';
COMMENT ON COLUMN raw.erp_goods_in_transit.prodnum IS 'Source header: PRODNUM';
COMMENT ON COLUMN raw.erp_goods_in_transit.prodname IS 'Source header: PRODNAME';
COMMENT ON COLUMN raw.erp_goods_in_transit.productqty IS 'Source header: PRODUCTQTY';
COMMENT ON COLUMN raw.erp_goods_in_transit.productvalues IS 'Source header: PRODUCTVALUES';

-- ERP_PURCHASE_GRN
CREATE TABLE IF NOT EXISTS raw.erp_purchase_grn (
    batch_id           BIGINT  NOT NULL REFERENCES meta.load_batch (batch_id),
    source_row_number  INTEGER NOT NULL,
    po_num                                   TEXT,
    vendor_name                              TEXT,
    po_date                                  TEXT,
    po_due_date                              TEXT,
    prod_type                                TEXT,
    prod_group                               TEXT,
    prod_category                            TEXT,
    prod_sub_category                        TEXT,
    prod_brand                               TEXT,
    prod_num                                 TEXT,
    product_name                             TEXT,
    df_indent_no                             TEXT,
    po_doc_qty                               TEXT,
    uom                                      TEXT,
    gin_num                                  TEXT,
    gin_date                                 TEXT,
    gin_doc_qty                              TEXT,
    gin_uom                                  TEXT,
    accepted_qty                             TEXT,
    rejected_qty                             TEXT,
    rrg_num                                  TEXT,
    rrg_qty                                  TEXT,
    rejection_reason                         TEXT,
    billpaynum                               TEXT,
    supp_inv_no                              TEXT,
    supp_inv_date                            TEXT,
    supp_inv_ref_no                          TEXT,
    supp_inv_ref_date                        TEXT,
    PRIMARY KEY (batch_id, source_row_number)
);
COMMENT ON TABLE raw.erp_purchase_grn IS 'As received from ERP_PURCHASE_GRN. Contract: loader/contracts/ERP_PURCHASE_GRN.json';
COMMENT ON COLUMN raw.erp_purchase_grn.po_num IS 'Source header: PO Num';
COMMENT ON COLUMN raw.erp_purchase_grn.vendor_name IS 'Source header: Vendor Name';
COMMENT ON COLUMN raw.erp_purchase_grn.po_date IS 'Source header: PO Date';
COMMENT ON COLUMN raw.erp_purchase_grn.po_due_date IS 'Source header: PO Due Date';
COMMENT ON COLUMN raw.erp_purchase_grn.prod_type IS 'Source header: Prod Type';
COMMENT ON COLUMN raw.erp_purchase_grn.prod_group IS 'Source header: Prod Group';
COMMENT ON COLUMN raw.erp_purchase_grn.prod_category IS 'Source header: Prod Category';
COMMENT ON COLUMN raw.erp_purchase_grn.prod_sub_category IS 'Source header: Prod Sub Category';
COMMENT ON COLUMN raw.erp_purchase_grn.prod_brand IS 'Source header: Prod Brand';
COMMENT ON COLUMN raw.erp_purchase_grn.prod_num IS 'Source header: Prod Num';
COMMENT ON COLUMN raw.erp_purchase_grn.product_name IS 'Source header: Product Name';
COMMENT ON COLUMN raw.erp_purchase_grn.df_indent_no IS 'Source header: DF / Indent No';
COMMENT ON COLUMN raw.erp_purchase_grn.po_doc_qty IS 'Source header: PO Doc Qty';
COMMENT ON COLUMN raw.erp_purchase_grn.uom IS 'Source header: UOM';
COMMENT ON COLUMN raw.erp_purchase_grn.gin_num IS 'Source header: GIN Num';
COMMENT ON COLUMN raw.erp_purchase_grn.gin_date IS 'Source header: GIN Date';
COMMENT ON COLUMN raw.erp_purchase_grn.gin_doc_qty IS 'Source header: GIN Doc Qty';
COMMENT ON COLUMN raw.erp_purchase_grn.gin_uom IS 'Source header: GIN UOM';
COMMENT ON COLUMN raw.erp_purchase_grn.accepted_qty IS 'Source header: Accepted Qty';
COMMENT ON COLUMN raw.erp_purchase_grn.rejected_qty IS 'Source header: Rejected Qty';
COMMENT ON COLUMN raw.erp_purchase_grn.rrg_num IS 'Source header: RRG Num';
COMMENT ON COLUMN raw.erp_purchase_grn.rrg_qty IS 'Source header: RRG Qty';
COMMENT ON COLUMN raw.erp_purchase_grn.rejection_reason IS 'Source header: Rejection Reason';
COMMENT ON COLUMN raw.erp_purchase_grn.billpaynum IS 'Source header: BILLPAYNUM';
COMMENT ON COLUMN raw.erp_purchase_grn.supp_inv_no IS 'Source header: Supp Inv No';
COMMENT ON COLUMN raw.erp_purchase_grn.supp_inv_date IS 'Source header: Supp Inv Date';
COMMENT ON COLUMN raw.erp_purchase_grn.supp_inv_ref_no IS 'Source header: Supp Inv Ref No';
COMMENT ON COLUMN raw.erp_purchase_grn.supp_inv_ref_date IS 'Source header: Supp Inv Ref Date';

-- ERP_ISSUE_TO_CHANNEL
CREATE TABLE IF NOT EXISTS raw.erp_issue_to_channel (
    batch_id           BIGINT  NOT NULL REFERENCES meta.load_batch (batch_id),
    source_row_number  INTEGER NOT NULL,
    docnum                                   TEXT,
    docopendate                              TEXT,
    issuetochannel                           TEXT,
    issuedfromchannel                        TEXT,
    prodnum                                  TEXT,
    prodname                                 TEXT,
    proddesc                                 TEXT,
    storename                                TEXT,
    binnum                                   TEXT,
    storeqty                                 TEXT,
    rate                                     TEXT,
    amount                                   TEXT,
    cgstamount                               TEXT,
    sgstamount                               TEXT,
    igstamount                               TEXT,
    totaltax                                 TEXT,
    amountplustax                            TEXT,
    bin_qty                                  TEXT,
    bin_due_qty                              TEXT,
    scanner_name                             TEXT,
    retuenqty                                TEXT,
    netqty                                   TEXT,
    invqty                                   TEXT,
    receiptqty                               TEXT,
    documentcreateusername                   TEXT,
    docapprovedusername                      TEXT,
    transportername                          TEXT,
    vehicleno                                TEXT,
    vehicleouttime                           TEXT,
    gatepassno                               TEXT,
    gatepasscreatedby                        TEXT,
    PRIMARY KEY (batch_id, source_row_number)
);
COMMENT ON TABLE raw.erp_issue_to_channel IS 'As received from ERP_ISSUE_TO_CHANNEL. Contract: loader/contracts/ERP_ISSUE_TO_CHANNEL.json';
COMMENT ON COLUMN raw.erp_issue_to_channel.docnum IS 'Source header: DOCNUM';
COMMENT ON COLUMN raw.erp_issue_to_channel.docopendate IS 'Source header: DOCOPENDATE';
COMMENT ON COLUMN raw.erp_issue_to_channel.issuetochannel IS 'Source header: ISSUETOCHANNEL';
COMMENT ON COLUMN raw.erp_issue_to_channel.issuedfromchannel IS 'Source header: ISSUEDFROMCHANNEL';
COMMENT ON COLUMN raw.erp_issue_to_channel.prodnum IS 'Source header: PRODNUM';
COMMENT ON COLUMN raw.erp_issue_to_channel.prodname IS 'Source header: PRODNAME';
COMMENT ON COLUMN raw.erp_issue_to_channel.proddesc IS 'Source header: PRODDESC';
COMMENT ON COLUMN raw.erp_issue_to_channel.storename IS 'Source header: STORENAME';
COMMENT ON COLUMN raw.erp_issue_to_channel.binnum IS 'Source header: BINNUM';
COMMENT ON COLUMN raw.erp_issue_to_channel.storeqty IS 'Source header: STOREQTY';
COMMENT ON COLUMN raw.erp_issue_to_channel.rate IS 'Source header: RATE';
COMMENT ON COLUMN raw.erp_issue_to_channel.amount IS 'Source header: AMOUNT';
COMMENT ON COLUMN raw.erp_issue_to_channel.cgstamount IS 'Source header: CGSTAMOUNT';
COMMENT ON COLUMN raw.erp_issue_to_channel.sgstamount IS 'Source header: SGSTAMOUNT';
COMMENT ON COLUMN raw.erp_issue_to_channel.igstamount IS 'Source header: IGSTAMOUNT';
COMMENT ON COLUMN raw.erp_issue_to_channel.totaltax IS 'Source header: TOTALTAX';
COMMENT ON COLUMN raw.erp_issue_to_channel.amountplustax IS 'Source header: AMOUNTPLUSTAX';
COMMENT ON COLUMN raw.erp_issue_to_channel.bin_qty IS 'Source header: BIN Qty';
COMMENT ON COLUMN raw.erp_issue_to_channel.bin_due_qty IS 'Source header: BIN Due Qty';
COMMENT ON COLUMN raw.erp_issue_to_channel.scanner_name IS 'Source header: Scanner Name';
COMMENT ON COLUMN raw.erp_issue_to_channel.retuenqty IS 'Source header: RETUENQTY';
COMMENT ON COLUMN raw.erp_issue_to_channel.netqty IS 'Source header: NETQTY';
COMMENT ON COLUMN raw.erp_issue_to_channel.invqty IS 'Source header: INVQTY';
COMMENT ON COLUMN raw.erp_issue_to_channel.receiptqty IS 'Source header: RECEIPTQTY';
COMMENT ON COLUMN raw.erp_issue_to_channel.documentcreateusername IS 'Source header: DOCUMENTCREATEUSERNAME';
COMMENT ON COLUMN raw.erp_issue_to_channel.docapprovedusername IS 'Source header: DOCAPPROVEDUSERNAME';
COMMENT ON COLUMN raw.erp_issue_to_channel.transportername IS 'Source header: TRANSPORTERNAME';
COMMENT ON COLUMN raw.erp_issue_to_channel.vehicleno IS 'Source header: VEHICLENO';
COMMENT ON COLUMN raw.erp_issue_to_channel.vehicleouttime IS 'Source header: VEHICLEOUTTIME';
COMMENT ON COLUMN raw.erp_issue_to_channel.gatepassno IS 'Source header: GATEPASSNO';
COMMENT ON COLUMN raw.erp_issue_to_channel.gatepasscreatedby IS 'Source header: GATEPASSCREATEDBY';

-- ERP_RECEIPT_FROM_CHANNEL
CREATE TABLE IF NOT EXISTS raw.erp_receipt_from_channel (
    batch_id           BIGINT  NOT NULL REFERENCES meta.load_batch (batch_id),
    source_row_number  INTEGER NOT NULL,
    docnum                                   TEXT,
    docopendate                              TEXT,
    refno                                    TEXT,
    issuetochannel                           TEXT,
    receiptfromchannel                       TEXT,
    prodnum                                  TEXT,
    prodname                                 TEXT,
    proddesc                                 TEXT,
    storename                                TEXT,
    binnum                                   TEXT,
    storeqty                                 TEXT,
    rate                                     TEXT,
    amount                                   TEXT,
    cgstamount                               TEXT,
    sgstamount                               TEXT,
    igstamount                               TEXT,
    totaltax                                 TEXT,
    amountplustax                            TEXT,
    scanqty                                  TEXT,
    scandueqty                               TEXT,
    scannername                              TEXT,
    retuenqty                                TEXT,
    netqty                                   TEXT,
    receiptqty                               TEXT,
    invqty                                   TEXT,
    documentcreateusername                   TEXT,
    docapprovedusername                      TEXT,
    transportername                          TEXT,
    vehicleno                                TEXT,
    vehicleouttime                           TEXT,
    gatepassno                               TEXT,
    gatepasscreatedby                        TEXT,
    PRIMARY KEY (batch_id, source_row_number)
);
COMMENT ON TABLE raw.erp_receipt_from_channel IS 'As received from ERP_RECEIPT_FROM_CHANNEL. Contract: loader/contracts/ERP_RECEIPT_FROM_CHANNEL.json';
COMMENT ON COLUMN raw.erp_receipt_from_channel.docnum IS 'Source header: DOCNUM';
COMMENT ON COLUMN raw.erp_receipt_from_channel.docopendate IS 'Source header: DOCOPENDATE';
COMMENT ON COLUMN raw.erp_receipt_from_channel.refno IS 'Source header: REFNO';
COMMENT ON COLUMN raw.erp_receipt_from_channel.issuetochannel IS 'Source header: ISSUETOCHANNEL';
COMMENT ON COLUMN raw.erp_receipt_from_channel.receiptfromchannel IS 'Source header: RECEIPTFROMCHANNEL';
COMMENT ON COLUMN raw.erp_receipt_from_channel.prodnum IS 'Source header: PRODNUM';
COMMENT ON COLUMN raw.erp_receipt_from_channel.prodname IS 'Source header: PRODNAME';
COMMENT ON COLUMN raw.erp_receipt_from_channel.proddesc IS 'Source header: PRODDESC';
COMMENT ON COLUMN raw.erp_receipt_from_channel.storename IS 'Source header: STORENAME';
COMMENT ON COLUMN raw.erp_receipt_from_channel.binnum IS 'Source header: BINNUM';
COMMENT ON COLUMN raw.erp_receipt_from_channel.storeqty IS 'Source header: STOREQTY';
COMMENT ON COLUMN raw.erp_receipt_from_channel.rate IS 'Source header: RATE';
COMMENT ON COLUMN raw.erp_receipt_from_channel.amount IS 'Source header: AMOUNT';
COMMENT ON COLUMN raw.erp_receipt_from_channel.cgstamount IS 'Source header: CGSTAMOUNT';
COMMENT ON COLUMN raw.erp_receipt_from_channel.sgstamount IS 'Source header: SGSTAMOUNT';
COMMENT ON COLUMN raw.erp_receipt_from_channel.igstamount IS 'Source header: IGSTAMOUNT';
COMMENT ON COLUMN raw.erp_receipt_from_channel.totaltax IS 'Source header: TOTALTAX';
COMMENT ON COLUMN raw.erp_receipt_from_channel.amountplustax IS 'Source header: AMOUNTPLUSTAX';
COMMENT ON COLUMN raw.erp_receipt_from_channel.scanqty IS 'Source header: SCANQTY';
COMMENT ON COLUMN raw.erp_receipt_from_channel.scandueqty IS 'Source header: SCANDUEQTY';
COMMENT ON COLUMN raw.erp_receipt_from_channel.scannername IS 'Source header: SCANNERNAME';
COMMENT ON COLUMN raw.erp_receipt_from_channel.retuenqty IS 'Source header: RETUENQTY';
COMMENT ON COLUMN raw.erp_receipt_from_channel.netqty IS 'Source header: NETQTY';
COMMENT ON COLUMN raw.erp_receipt_from_channel.receiptqty IS 'Source header: RECEIPTQTY';
COMMENT ON COLUMN raw.erp_receipt_from_channel.invqty IS 'Source header: INVQTY';
COMMENT ON COLUMN raw.erp_receipt_from_channel.documentcreateusername IS 'Source header: DOCUMENTCREATEUSERNAME';
COMMENT ON COLUMN raw.erp_receipt_from_channel.docapprovedusername IS 'Source header: DOCAPPROVEDUSERNAME';
COMMENT ON COLUMN raw.erp_receipt_from_channel.transportername IS 'Source header: TRANSPORTERNAME';
COMMENT ON COLUMN raw.erp_receipt_from_channel.vehicleno IS 'Source header: VEHICLENO';
COMMENT ON COLUMN raw.erp_receipt_from_channel.vehicleouttime IS 'Source header: VEHICLEOUTTIME';
COMMENT ON COLUMN raw.erp_receipt_from_channel.gatepassno IS 'Source header: GATEPASSNO';
COMMENT ON COLUMN raw.erp_receipt_from_channel.gatepasscreatedby IS 'Source header: GATEPASSCREATEDBY';

-- ERP_PENDING_PO
CREATE TABLE IF NOT EXISTS raw.erp_pending_po (
    batch_id           BIGINT  NOT NULL REFERENCES meta.load_batch (batch_id),
    source_row_number  INTEGER NOT NULL,
    docnum                                   TEXT,
    docopendate                              TEXT,
    docrefnum                                TEXT,
    docrefdate                               TEXT,
    contactname                              TEXT,
    prodtypename                             TEXT,
    prodgroupname                            TEXT,
    category                                 TEXT,
    sub_category                             TEXT,
    prodbrandname                            TEXT,
    prodnum                                  TEXT,
    products_name                            TEXT,
    proddesc                                 TEXT,
    buyernumber                              TEXT,
    buyerdesc                                TEXT,
    docduedate                               TEXT,
    orderqty                                 TEXT,
    grnqty                                   TEXT,
    adjustedgrnqty                           TEXT,
    returned_qty                             TEXT,
    returned_value                           TEXT,
    actualgrnadjqty_afterreturn              TEXT,
    pending                                  TEXT,
    pendingongrn                             TEXT,
    uom                                      TEXT,
    purchaseprice                            TEXT,
    currencycode                             TEXT,
    purchase_amount_fc                       TEXT,
    purchase_amount                          TEXT,
    status                                   TEXT,
    attachphypathimage10                     TEXT,
    balance_excessqty                        TEXT,
    pendingamount                            TEXT,
    indnum                                   TEXT,
    balance_po_adjqty                        TEXT,
    supplier_invoice_rate                    TEXT,
    approve_excess_gin_qty                   TEXT,
    grnnum                                   TEXT,
    grndoccreateddate                        TEXT,
    grndocopendate                           TEXT,
    diffsuprateporate                        TEXT,
    createdbyuser                            TEXT,
    partnername                              TEXT,
    openpurchaseorders                       TEXT,
    PRIMARY KEY (batch_id, source_row_number)
);
COMMENT ON TABLE raw.erp_pending_po IS 'As received from ERP_PENDING_PO. Contract: loader/contracts/ERP_PENDING_PO.json';
COMMENT ON COLUMN raw.erp_pending_po.docnum IS 'Source header: DOCNUM';
COMMENT ON COLUMN raw.erp_pending_po.docopendate IS 'Source header: DOCOPENDATE';
COMMENT ON COLUMN raw.erp_pending_po.docrefnum IS 'Source header: DOCREFNUM';
COMMENT ON COLUMN raw.erp_pending_po.docrefdate IS 'Source header: DOCREFDATE';
COMMENT ON COLUMN raw.erp_pending_po.contactname IS 'Source header: CONTACTNAME';
COMMENT ON COLUMN raw.erp_pending_po.prodtypename IS 'Source header: PRODTYPENAME';
COMMENT ON COLUMN raw.erp_pending_po.prodgroupname IS 'Source header: PRODGROUPNAME';
COMMENT ON COLUMN raw.erp_pending_po.category IS 'Source header: Category';
COMMENT ON COLUMN raw.erp_pending_po.sub_category IS 'Source header: Sub Category';
COMMENT ON COLUMN raw.erp_pending_po.prodbrandname IS 'Source header: PRODBRANDNAME';
COMMENT ON COLUMN raw.erp_pending_po.prodnum IS 'Source header: PRODNUM';
COMMENT ON COLUMN raw.erp_pending_po.products_name IS 'Source header: Products Name';
COMMENT ON COLUMN raw.erp_pending_po.proddesc IS 'Source header: PRODDESC';
COMMENT ON COLUMN raw.erp_pending_po.buyernumber IS 'Source header: BUYERNUMBER';
COMMENT ON COLUMN raw.erp_pending_po.buyerdesc IS 'Source header: BUYERDESC';
COMMENT ON COLUMN raw.erp_pending_po.docduedate IS 'Source header: DOCDUEDATE';
COMMENT ON COLUMN raw.erp_pending_po.orderqty IS 'Source header: ORDERQTY';
COMMENT ON COLUMN raw.erp_pending_po.grnqty IS 'Source header: GRNQTY';
COMMENT ON COLUMN raw.erp_pending_po.adjustedgrnqty IS 'Source header: ADJUSTEDGRNQTY';
COMMENT ON COLUMN raw.erp_pending_po.returned_qty IS 'Source header: Returned Qty';
COMMENT ON COLUMN raw.erp_pending_po.returned_value IS 'Source header: Returned Value';
COMMENT ON COLUMN raw.erp_pending_po.actualgrnadjqty_afterreturn IS 'Source header: ACTUALGRNADJQTY AFTERRETURN';
COMMENT ON COLUMN raw.erp_pending_po.pending IS 'Source header: PENDING';
COMMENT ON COLUMN raw.erp_pending_po.pendingongrn IS 'Source header: PendingOnGRN';
COMMENT ON COLUMN raw.erp_pending_po.uom IS 'Source header: UOM';
COMMENT ON COLUMN raw.erp_pending_po.purchaseprice IS 'Source header: PURCHASEPRICE';
COMMENT ON COLUMN raw.erp_pending_po.currencycode IS 'Source header: CURRENCYCODE';
COMMENT ON COLUMN raw.erp_pending_po.purchase_amount_fc IS 'Source header: Purchase Amount FC';
COMMENT ON COLUMN raw.erp_pending_po.purchase_amount IS 'Source header: Purchase Amount';
COMMENT ON COLUMN raw.erp_pending_po.status IS 'Source header: STATUS';
COMMENT ON COLUMN raw.erp_pending_po.attachphypathimage10 IS 'Source header: ATTACHPHYPATHIMAGE10';
COMMENT ON COLUMN raw.erp_pending_po.balance_excessqty IS 'Source header: BALANCE/EXCESSQty';
COMMENT ON COLUMN raw.erp_pending_po.pendingamount IS 'Source header: PENDINGAMOUNT';
COMMENT ON COLUMN raw.erp_pending_po.indnum IS 'Source header: INDNUM';
COMMENT ON COLUMN raw.erp_pending_po.balance_po_adjqty IS 'Source header: BALANCE_PO_ADJQTY';
COMMENT ON COLUMN raw.erp_pending_po.supplier_invoice_rate IS 'Source header: Supplier Invoice Rate';
COMMENT ON COLUMN raw.erp_pending_po.approve_excess_gin_qty IS 'Source header: Approve Excess Gin Qty';
COMMENT ON COLUMN raw.erp_pending_po.grnnum IS 'Source header: GRNNUM';
COMMENT ON COLUMN raw.erp_pending_po.grndoccreateddate IS 'Source header: GRNDOCCREATEDDATE';
COMMENT ON COLUMN raw.erp_pending_po.grndocopendate IS 'Source header: GRNDOCOPENDATE';
COMMENT ON COLUMN raw.erp_pending_po.diffsuprateporate IS 'Source header: DIFFSUPRATEPORATE';
COMMENT ON COLUMN raw.erp_pending_po.createdbyuser IS 'Source header: CREATEDBYUSER';
COMMENT ON COLUMN raw.erp_pending_po.partnername IS 'Source header: PARTNERNAME';
COMMENT ON COLUMN raw.erp_pending_po.openpurchaseorders IS 'Source header: OPENPURCHASEORDERS';

-- ERP_PRODUCT_MASTER_LIST
CREATE TABLE IF NOT EXISTS raw.erp_product_master_list (
    batch_id           BIGINT  NOT NULL REFERENCES meta.load_batch (batch_id),
    source_row_number  INTEGER NOT NULL,
    sku_no                                   TEXT,
    prodname                                 TEXT,
    proddesc                                 TEXT,
    uomname                                  TEXT,
    prodtypename                             TEXT,
    category                                 TEXT,
    subcategory                              TEXT,
    prodgroupname                            TEXT,
    prodbackofficecode                       TEXT,
    prodbrandname                            TEXT,
    prodclassname                            TEXT,
    proddimtypename                          TEXT,
    proddimlength                            TEXT,
    proddimwidth                             TEXT,
    proddimheight                            TEXT,
    lengthuom                                TEXT,
    proddimvolume                            TEXT,
    proddimnetweight                         TEXT,
    weightuom                                TEXT,
    proddimgrossweight                       TEXT,
    prodpropertyname1                        TEXT,
    prodpropertyname2                        TEXT,
    prodpropertyname3                        TEXT,
    prodpropertyname4                        TEXT,
    prodpropertyname5                        TEXT,
    prodpropertyname6                        TEXT,
    innerproddimtypename                     TEXT,
    innerproddimlength                       TEXT,
    innerproddimwidth                        TEXT,
    innerproddimheight                       TEXT,
    innerlengthuom                           TEXT,
    innerproddimvolume                       TEXT,
    innerproddimnetweight                    TEXT,
    innerweightuom                           TEXT,
    innerproddimgrossweight                  TEXT,
    saccode                                  TEXT,
    prodbarcodenum                           TEXT,
    size                                     TEXT,
    prodfitname                              TEXT,
    prodcolorname                            TEXT,
    prodconditionname                        TEXT,
    prodhsncode                              TEXT,
    mrp                                      TEXT,
    retailprice                              TEXT,
    cost                                     TEXT,
    generalpurchase                          TEXT,
    cgstperc                                 TEXT,
    sgstperc                                 TEXT,
    igstperc                                 TEXT,
    productudf1                              TEXT,
    productudf2                              TEXT,
    productudf3                              TEXT,
    productudf4                              TEXT,
    productudf5                              TEXT,
    productudf6                              TEXT,
    productudf7                              TEXT,
    productudf8                              TEXT,
    createdon                                TEXT,
    createdby                                TEXT,
    lastupdatedon                            TEXT,
    productimgfilename                       TEXT,
    updatedby                                TEXT,
    ean13                                    TEXT,
    prodhsnwisetaxapplicable                 TEXT,
    active_inactive                          TEXT,
    PRIMARY KEY (batch_id, source_row_number)
);
COMMENT ON TABLE raw.erp_product_master_list IS 'As received from ERP_PRODUCT_MASTER_LIST. Contract: loader/contracts/ERP_PRODUCT_MASTER_LIST.json';
COMMENT ON COLUMN raw.erp_product_master_list.sku_no IS 'Source header: SKU No';
COMMENT ON COLUMN raw.erp_product_master_list.prodname IS 'Source header: PRODNAME';
COMMENT ON COLUMN raw.erp_product_master_list.proddesc IS 'Source header: PRODDESC';
COMMENT ON COLUMN raw.erp_product_master_list.uomname IS 'Source header: UOMNAME';
COMMENT ON COLUMN raw.erp_product_master_list.prodtypename IS 'Source header: PRODTYPENAME';
COMMENT ON COLUMN raw.erp_product_master_list.category IS 'Source header: CATEGORY';
COMMENT ON COLUMN raw.erp_product_master_list.subcategory IS 'Source header: SUBCATEGORY';
COMMENT ON COLUMN raw.erp_product_master_list.prodgroupname IS 'Source header: PRODGROUPNAME';
COMMENT ON COLUMN raw.erp_product_master_list.prodbackofficecode IS 'Source header: PRODBACKOFFICECODE';
COMMENT ON COLUMN raw.erp_product_master_list.prodbrandname IS 'Source header: PRODBRANDNAME';
COMMENT ON COLUMN raw.erp_product_master_list.prodclassname IS 'Source header: PRODCLASSNAME';
COMMENT ON COLUMN raw.erp_product_master_list.proddimtypename IS 'Source header: PRODDIMTYPENAME';
COMMENT ON COLUMN raw.erp_product_master_list.proddimlength IS 'Source header: PRODDIMLENGTH';
COMMENT ON COLUMN raw.erp_product_master_list.proddimwidth IS 'Source header: PRODDIMWIDTH';
COMMENT ON COLUMN raw.erp_product_master_list.proddimheight IS 'Source header: PRODDIMHEIGHT';
COMMENT ON COLUMN raw.erp_product_master_list.lengthuom IS 'Source header: LENGTHUOM';
COMMENT ON COLUMN raw.erp_product_master_list.proddimvolume IS 'Source header: PRODDIMVOLUME';
COMMENT ON COLUMN raw.erp_product_master_list.proddimnetweight IS 'Source header: PRODDIMNETWEIGHT';
COMMENT ON COLUMN raw.erp_product_master_list.weightuom IS 'Source header: WEIGHTUOM';
COMMENT ON COLUMN raw.erp_product_master_list.proddimgrossweight IS 'Source header: PRODDIMGROSSWEIGHT';
COMMENT ON COLUMN raw.erp_product_master_list.prodpropertyname1 IS 'Source header: PRODPROPERTYNAME1';
COMMENT ON COLUMN raw.erp_product_master_list.prodpropertyname2 IS 'Source header: PRODPROPERTYNAME2';
COMMENT ON COLUMN raw.erp_product_master_list.prodpropertyname3 IS 'Source header: PRODPROPERTYNAME3';
COMMENT ON COLUMN raw.erp_product_master_list.prodpropertyname4 IS 'Source header: PRODPROPERTYNAME4';
COMMENT ON COLUMN raw.erp_product_master_list.prodpropertyname5 IS 'Source header: PRODPROPERTYNAME5';
COMMENT ON COLUMN raw.erp_product_master_list.prodpropertyname6 IS 'Source header: PRODPROPERTYNAME6';
COMMENT ON COLUMN raw.erp_product_master_list.innerproddimtypename IS 'Source header: INNERPRODDIMTYPENAME';
COMMENT ON COLUMN raw.erp_product_master_list.innerproddimlength IS 'Source header: INNERPRODDIMLENGTH';
COMMENT ON COLUMN raw.erp_product_master_list.innerproddimwidth IS 'Source header: INNERPRODDIMWIDTH';
COMMENT ON COLUMN raw.erp_product_master_list.innerproddimheight IS 'Source header: INNERPRODDIMHEIGHT';
COMMENT ON COLUMN raw.erp_product_master_list.innerlengthuom IS 'Source header: INNERLENGTHUOM';
COMMENT ON COLUMN raw.erp_product_master_list.innerproddimvolume IS 'Source header: INNERPRODDIMVOLUME';
COMMENT ON COLUMN raw.erp_product_master_list.innerproddimnetweight IS 'Source header: INNERPRODDIMNETWEIGHT';
COMMENT ON COLUMN raw.erp_product_master_list.innerweightuom IS 'Source header: INNERWEIGHTUOM';
COMMENT ON COLUMN raw.erp_product_master_list.innerproddimgrossweight IS 'Source header: INNERPRODDIMGROSSWEIGHT';
COMMENT ON COLUMN raw.erp_product_master_list.saccode IS 'Source header: SACCODE';
COMMENT ON COLUMN raw.erp_product_master_list.prodbarcodenum IS 'Source header: PRODBARCODENUM';
COMMENT ON COLUMN raw.erp_product_master_list.size IS 'Source header: SIZE';
COMMENT ON COLUMN raw.erp_product_master_list.prodfitname IS 'Source header: PRODFITNAME';
COMMENT ON COLUMN raw.erp_product_master_list.prodcolorname IS 'Source header: PRODCOLORNAME';
COMMENT ON COLUMN raw.erp_product_master_list.prodconditionname IS 'Source header: PRODCONDITIONNAME';
COMMENT ON COLUMN raw.erp_product_master_list.prodhsncode IS 'Source header: PRODHSNCODE';
COMMENT ON COLUMN raw.erp_product_master_list.mrp IS 'Source header: MRP';
COMMENT ON COLUMN raw.erp_product_master_list.retailprice IS 'Source header: RETAILPRICE';
COMMENT ON COLUMN raw.erp_product_master_list.cost IS 'Source header: COST';
COMMENT ON COLUMN raw.erp_product_master_list.generalpurchase IS 'Source header: GENERALPURCHASE';
COMMENT ON COLUMN raw.erp_product_master_list.cgstperc IS 'Source header: CGSTPERC';
COMMENT ON COLUMN raw.erp_product_master_list.sgstperc IS 'Source header: SGSTPERC';
COMMENT ON COLUMN raw.erp_product_master_list.igstperc IS 'Source header: IGSTPERC';
COMMENT ON COLUMN raw.erp_product_master_list.productudf1 IS 'Source header: PRODUCTUDF1';
COMMENT ON COLUMN raw.erp_product_master_list.productudf2 IS 'Source header: PRODUCTUDF2';
COMMENT ON COLUMN raw.erp_product_master_list.productudf3 IS 'Source header: PRODUCTUDF3';
COMMENT ON COLUMN raw.erp_product_master_list.productudf4 IS 'Source header: PRODUCTUDF4';
COMMENT ON COLUMN raw.erp_product_master_list.productudf5 IS 'Source header: PRODUCTUDF5';
COMMENT ON COLUMN raw.erp_product_master_list.productudf6 IS 'Source header: PRODUCTUDF6';
COMMENT ON COLUMN raw.erp_product_master_list.productudf7 IS 'Source header: PRODUCTUDF7';
COMMENT ON COLUMN raw.erp_product_master_list.productudf8 IS 'Source header: PRODUCTUDF8';
COMMENT ON COLUMN raw.erp_product_master_list.createdon IS 'Source header: CREATEDON';
COMMENT ON COLUMN raw.erp_product_master_list.createdby IS 'Source header: CREATEDBY';
COMMENT ON COLUMN raw.erp_product_master_list.lastupdatedon IS 'Source header: LASTUPDATEDON';
COMMENT ON COLUMN raw.erp_product_master_list.productimgfilename IS 'Source header: PRODUCTIMGFILENAME';
COMMENT ON COLUMN raw.erp_product_master_list.updatedby IS 'Source header: UPDATEDBY';
COMMENT ON COLUMN raw.erp_product_master_list.ean13 IS 'Source header: EAN13';
COMMENT ON COLUMN raw.erp_product_master_list.prodhsnwisetaxapplicable IS 'Source header: PRODHSNWISETAXAPPLICABLE';
COMMENT ON COLUMN raw.erp_product_master_list.active_inactive IS 'Source header: ACTIVE/INACTIVE';

CREATE TABLE IF NOT EXISTS core.fact_stock_status (
    stock_status_id        BIGINT        GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    snapshot_date_key      INTEGER       NOT NULL REFERENCES core.dim_date (date_key),
    product_key            INTEGER       NOT NULL REFERENCES core.dim_product (product_key),
    source_sku_code        VARCHAR(60)   NOT NULL,
    qty_in_hand            NUMERIC(14,3),
    usable_qty             NUMERIC(14,3),
    unusable_qty           NUMERIC(14,3),
    allocated_qty          NUMERIC(14,3),
    available_to_allocate_qty NUMERIC(14,3),
    po_receivable_qty      NUMERIC(14,3),
    average_rate           NUMERIC(14,4),
    closing_value          NUMERIC(16,2),
    batch_id               BIGINT        NOT NULL REFERENCES meta.load_batch (batch_id),
    source_row_number      INTEGER       NOT NULL,
    CONSTRAINT uq_fact_stock_status UNIQUE (snapshot_date_key, source_sku_code)
);
COMMENT ON TABLE core.fact_stock_status IS 'Company-wide stock per product and day from Expand Stock Listing Details (Consolidated, all channels). Not per location.';
COMMENT ON COLUMN core.fact_stock_status.qty_in_hand IS 'QTYINHAND: all stock held (equals the Inventory Position total over every location)';
COMMENT ON COLUMN core.fact_stock_status.usable_qty IS 'Usable Stock';
COMMENT ON COLUMN core.fact_stock_status.unusable_qty IS 'Unusable Stock: counts as blocked on the reorder page';
COMMENT ON COLUMN core.fact_stock_status.allocated_qty IS 'Allocated Stock (reserved for orders): counts as blocked on the reorder page';
COMMENT ON COLUMN core.fact_stock_status.available_to_allocate_qty IS 'Stock Available to Allocate';
COMMENT ON COLUMN core.fact_stock_status.po_receivable_qty IS 'TOTALPORECEIVABLE: quantity still to be received on POs';
COMMENT ON COLUMN core.fact_stock_status.average_rate IS 'AVGRATE';
COMMENT ON COLUMN core.fact_stock_status.closing_value IS 'CLOSEVALUE';

CREATE TABLE IF NOT EXISTS core.fact_goods_in_transit (
    goods_in_transit_id    BIGINT        GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    snapshot_date_key      INTEGER       NOT NULL REFERENCES core.dim_date (date_key),
    document_number        VARCHAR(60)   NOT NULL,
    document_date_key      INTEGER       REFERENCES core.dim_date (date_key),
    destination_name       VARCHAR(200),
    product_key            INTEGER       NOT NULL REFERENCES core.dim_product (product_key),
    source_sku_code        VARCHAR(60)   NOT NULL,
    qty                    NUMERIC(14,3) NOT NULL,
    value                  NUMERIC(16,2),
    batch_id               BIGINT        NOT NULL REFERENCES meta.load_batch (batch_id),
    source_row_number      INTEGER       NOT NULL
);
COMMENT ON TABLE core.fact_goods_in_transit IS 'Expand Goods InTransit: issue documents not yet received, per day it was exported. Destination and date from Issue to Channel (same DOCNUM) when loaded; NULL otherwise.';
COMMENT ON COLUMN core.fact_goods_in_transit.destination_name IS 'ISSUETOCHANNEL of the same document in Issue to Channel (Expand channel name); NULL when the document is in no loaded Issue to Channel file';

UPDATE meta.pipeline_setting
SET setting_value = 'yesterday',
    description = 'Last business date kept: ''yesterday'' = the day before the transform runs (India time), or a fixed YYYY-MM-DD. Rows after it are excluded at staging; stock snapshots of the next day are kept (morning export = closing stock). Owner, 25 Nov 2026.',
    updated_at = CURRENT_TIMESTAMP
WHERE setting_key = 'prototype_period_end';

INSERT INTO meta.schema_version (version, migration_file, description)
VALUES ('2.20', '280_expand_daily_sources.sql', 'Expand daily export sources (Stock Listing, Goods InTransit, Pending PO to core; Purchase GRN, Issue to / Receipt from Channel, Product Master List raw); period end follows the data')
ON CONFLICT (migration_file) DO NOTHING;

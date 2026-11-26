# Expand smERP report exploration (19 Nov 2026)

Read-only exploration of `server5.expandoncloud.com` with the personal login, financial year 2026-27. Reports were run for one day to
read their columns; files stayed in a scratch folder. Nothing in Expand was changed.

## 1. The answer: your files come from "Dynamic Reports"

Expand has **two** report centres:

| | Report Centre (`Report/ReportLinkCentre.aspx`) | **Dynamic Reports** (`Report/rptAdminCentre.aspx`, menu Reports) |
|---|---|---|
| Count | ~145 (12 modules) | **296** |
| Output | formatted printable layouts (titles, totals, page headers) | **flat tables with database field names** (BILLNUM, PRODNUM, ...) |
| Run | report button, file link via `FileServer.ashx` | `Report/ReportPreview.aspx?pop=1&ReportID=<id>`: dates, Consolidated, channels, **⇒ (Go)**, then **Excel** button |
| This login | 31 reports refuse to run ("Employee is not associated with any Department") | **all tried ran fine** |

The 85 report-centre reports matched none of the loaded files. The Dynamic Reports match them column for column:

| Warehouse source | Dynamic Report (index, ReportID) | Match |
|---|---|---|
| ERP_RETAIL_SALES | **Retail Sales** (30, 6360670931521706241) | exact, 75 columns (plus Cost Rate) |
| ERP_DOMESTIC_SALES | **Domestic Sales** (15, 6360669685367194881) | exact, 61 columns |
| ERP_RETAIL_RETURN | **Retail Sales Return** (40, 6361594801619378171) | exact, 41 columns |
| ERP_DOMESTIC_RETURN | **Domestic Sale Return** (101) | exact, 60 columns |
| ERP_PURCHASE_ORDER | **Pending Purchase Order** (31, 6361051141593182951) | same report; the loaded `_v2` file was hand-edited (headers renamed, e.g. DOCNUM to "PO No.", 6 columns dropped). The loader contract must be pointed at the raw layout |
| ERP_ITEM_MASTER | **Product Master List** (18, 6360670742474760701) | exact (the loaded file has one extra hand-added column) |
| ERP_INVENTORY_SNAPSHOT | Inventory Position At all Channels (report centre, module 7, id 405) | exact (Consolidated + all channels; takes ~4 min, 7.9 MB) |
| ERP_GRN_REGISTER | MRN Register (report centre, 7 / 11213) | per contract |
| ERP_STOCK_TRANSFER_OUT / IN | **not found yet**. Columns (DOCNUM, TAGGEDDOCUMENTANDQTY, DEPARTMENTNAME, PRODTRANSQTY, STOREDETAILS, JOBCARDPROCESSNUM) look like a document-list export. Nearest Dynamic Reports: Issue to Channel Report (220) and Receipt from Channel (402), which have richer columns (issue/receipt channel, store, bin, qty, return qty, net qty, invoice qty) | open |
| ERP_DOC_STOCK_MOVEMENT | Document Wise Stock Movement (report centre 7 / 937) | per contract |

## 2. Dynamic Reports that close the gaps

| Gap | Dynamic Report | Columns |
|---|---|---|
| Blocked / unusable stock, allocated stock, PO receivable | **Stock Listing Details** (310) | Usable Stock, Unusable Stock, Allocated Stock, Stock Available to Allocate, Stock Valuation Price, Productstocklevel, TOTALPORECEIVABLE, batch and item fields |
| Stock in transit | **Goods InTransit** (268); Product-wise Transit Closing (349) | DOCNUM, PRODNUM, qty, value |
| GRN / goods under QC | **Purchase Goods Receipt Note** (278) | PO, GIN no/date, GIN qty, Accepted Qty, Rejected Qty, rejection reason, supplier invoice |
| Movements between channels | Issue to Channel Report (220), Receipt from Channel (402) | from/to channel, store, qty, return, net, invoice qty |
| Cost price | Retail Sales has **Cost Rate**; Product Master List has COST; Stock Listing has Stock Valuation Price | |
| One sales file for everything | **Sales for Analytics** (378), 78 columns, doc type + channel | could replace the four sales/return files; to be checked |
| Expand's own reorder levels | Products Reached Re-order level (373), Store Wise ... Re-order level (386), Reminder (372), Max (371) | slow to run |
| Ageing | Inventory Ageing Details (351) / Analysis (350) | slow |

Not run (timed out under load, try singly): Sales Register (329), Item Wise Sales Register (340), Sale Month Wise (381), Sales and
Inventory Closing (380), Store Wise Stock Value (399), Shop in Shop Data Analytics (377), Channel Sales Based on DN (271),
Invoice Stock Transfer (221), Stores Transfer Details (390), Stock Inward Outward Register (324).

Marketplace sales (Amazon, Blinkit, Instamart) and the WMS dispatch report are not in Expand. Marketplace shipment Report (216) may
cover part of it.

## 3. Things that matter for the automation

- **Dynamic report run:** open `ReportPreview.aspx?pop=1&ReportID=<id>`, set From/To, tick Consolidated and Select All channels,
  press ⇒ (Go); the grid loads in the page; the **Excel** button exports it. Plain web requests work (verified for headers);
  the Excel button still needs one test.
- **Google Sheets export:** each Dynamic Report has a Google Sheet button with an **Append** option and "Save for GSheet". This may
  let Expand itself push a report to a Google Sheet on a schedule, with no PC. Worth testing.
- One login session runs one report at a time. An aborted request keeps running on the server and blocks the session for minutes,
  so the job must run reports one by one, with generous timeouts, and never abort and retry quickly.
- Report-centre reports keep the date range in the session (press "Set Date" first); Dynamic Reports take the dates on the page.
- The default "Head Office" scope returns empty reports; always tick Consolidated + all channels.

## 4. Proposed daily list (for the owner to approve)

| # | Report | Window | Why |
|---|---|---|---|
| 1 | Inventory Position At all Channels (centre 405) | today, snapshot | stock per location, already loaded |
| 2 | Retail Sales (dyn 30) | financial year to yesterday | sales, already loaded |
| 3 | Domestic Sales (dyn 15) | financial year to yesterday | sales, already loaded |
| 4 | Retail Sales Return (dyn 40) | financial year to yesterday | returns, already loaded |
| 5 | Domestic Sale Return (dyn 101) | financial year to yesterday | returns, already loaded |
| 6 | Pending Purchase Order (dyn 31) | financial year | open POs, already loaded (contract update needed) |
| 7 | Stock Listing Details (dyn 310) | today | usable/unusable/allocated stock for the reorder rule (new) |
| 8 | Goods InTransit (dyn 268) | today | stock in transit (new) |
| 9 | Purchase Goods Receipt Note (dyn 278) | month to date | GRN, accepted/rejected (new) |
| 10 | Issue to Channel (dyn 220) + Receipt from Channel (dyn 402) | month to date | transfers (replaces the unknown stock transfer files, new contracts) |
| weekly | Product Master List (dyn 18) | n/a | product changes |

**Approved by the owner on 19 Nov 2026** and built into `expand-data-sync/reports.json`. Samples of every report were downloaded
and checked the same day. Facts learnt while doing it: the Dynamic Reports' interval box must be "Any" or the dates are ignored
(it defaulted to "Week"); the Excel button answers with a `FileServer.ashx?dlt=1&dnld=1...` link; Stock Listing Details is
~180 MB because of embedded product photos (0.75 MB without them, 5,925 products) and takes ~3.5 min; the full Product Master
List is ~22 MB and ~4 min (its date range filters on last-updated date); Pending Purchase Order for the year is ~28 MB, ~50 s;
Goods InTransit gives no file for a single day, so it is asked for the financial year to date.

**First runs of the Python job (25 Nov 2026), two traps found and fixed:**
- **Browser language decides the dates inside the export.** With an en-US browser, Domestic Sale Return came back with day and
  month swapped for every date whose day is 12 or less (1 Aug became 8 Jan). With en-IN (what people use) the dates are right and
  the date boxes take DD-MM-YYYY. The job uses en-IN and formats dates the way the page shows them.
- **Expand's .xlsx files declare their size as A1:A1.** openpyxl in read-only mode then reads one column. Hand-downloaded files
  never showed this because they had been re-saved in Excel. `warehouse/loader/readers.py` now calls `reset_dimensions()`.
- Also: the first Dynamic Report of a session resets the dates when the interval switches to "Any"; the job sends them again.
- Contract dry runs on the job's files: Retail Sales FY (37,190 rows), Retail Sales Return (5,060), Domestic Sale Return (1,752) all pass.

## 5. Next steps

1. Owner approves the list (or trims it).
2. Test one Excel export per report and write loader contracts for the new ones (310, 268, 278, 220, 402) and the raw Pending PO layout.
3. Test the Google Sheets "Save for GSheet" option: if Expand can push on a schedule, the PC is not needed.
4. Rewrite `expand-data-sync` to use plain web requests for these reports instead of screen selectors.

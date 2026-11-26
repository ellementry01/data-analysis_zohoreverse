"""Filing of the daily Expand reports into the exports tree (loader/inbox_sync.py). No database needed."""
import csv
import hashlib
import json

from loader import inbox_sync as ib


def make(folder, name, content: bytes, **meta):
    (folder / name).write_bytes(content)
    m = {"source": "ERP_RETAIL_SALES", "kind": "period", "original_name": "Retail Sales.xls", "downloaded_at": "2026-11-19T01:40:00+00:00",
         "period_from": "2026-04-01", "period_to": "2026-11-18", "as_of": None, "report": "retail_sales",
         "sha256": hashlib.sha256(content).hexdigest()}
    m.update(meta)
    (folder / (name + ".meta.json")).write_text(json.dumps(m), encoding="utf-8")


def manifest(exports):
    return list(csv.DictReader(open(exports / "MANIFEST.tsv", encoding="utf-8"), delimiter="\t"))


def test_a_period_report_is_filed_under_its_financial_year_and_listed_once(tmp_path):
    ex, inbox = tmp_path / "exports", tmp_path / "inbox"; ex.mkdir(); inbox.mkdir()
    make(inbox, "ERP_RETAIL_SALES__2026-04-01_2026-11-18__ab12cd34.xls", b"sales")
    done, problems = ib.process_folder(ex, inbox)
    assert not problems and "filed as transactional/FY2026-27/ERP_RETAIL_SALES__2026-04-01_2026-11-18.xls" in done[0]
    assert (ex / "transactional/FY2026-27/ERP_RETAIL_SALES__2026-04-01_2026-11-18.xls").read_bytes() == b"sales"
    assert (ex / "_originals/expand_2026-11-19/ERP_RETAIL_SALES__2026-04-01_2026-11-18__ab12cd34.xls").exists()
    row, = manifest(ex)
    assert row["source"] == "ERP_RETAIL_SALES" and row["period"] == "2026-04-01..2026-11-18" and row["as_of"] == ""
    done, problems = ib.process_folder(ex, inbox)                                  # running it again changes nothing
    assert "skipped" in done[0] and len(manifest(ex)) == 1


def test_snapshots_and_state_reports_carry_the_download_day_as_their_as_of_date(tmp_path):
    ex, inbox = tmp_path / "exports", tmp_path / "inbox"; ex.mkdir(); inbox.mkdir()
    make(inbox, "ERP_INVENTORY_SNAPSHOT__2026-11-19__11111111.xls", b"stock", source="ERP_INVENTORY_SNAPSHOT", kind="snapshot",
         as_of="2026-11-19", period_from=None, period_to=None)
    make(inbox, "ERP_PURCHASE_ORDER__2026-11-19__22222222.xlsx", b"po", source="ERP_PURCHASE_ORDER", kind="state", as_of="2026-11-19",
         period_from=None, period_to=None, original_name="po.xlsx")
    ib.process_folder(ex, inbox)
    rows = {r["source"]: r for r in manifest(ex)}
    assert rows["ERP_INVENTORY_SNAPSHOT"]["file"] == "snapshots/2026-11-19/ERP_INVENTORY_SNAPSHOT__2026-11-19.xls"
    assert rows["ERP_INVENTORY_SNAPSHOT"]["as_of"] == "2026-11-19" and "as-of assumed" in rows["ERP_INVENTORY_SNAPSHOT"]["note"]
    assert rows["ERP_PURCHASE_ORDER"]["file"] == "state/ERP_PURCHASE_ORDER__FY2026-27.xlsx"


def test_a_damaged_file_a_missing_report_and_an_unknown_source_are_refused(tmp_path):
    ex, inbox = tmp_path / "exports", tmp_path / "inbox"; ex.mkdir(); inbox.mkdir()
    make(inbox, "a.xls", b"good"); (inbox / "a.xls").write_bytes(b"damaged")           # checksum no longer matches
    make(inbox, "b.xls", b"x", source="SOMETHING_ELSE")
    (inbox / "c.xls.meta.json").write_text("{}", encoding="utf-8")                      # sidecar without its report
    done, problems = ib.process_folder(ex, inbox)
    assert not done and len(problems) == 3
    assert any("checksum" in p for p in problems) and any("not one the daily export" in p for p in problems) and any("missing" in p for p in problems)
    assert not (ex / "MANIFEST.tsv").exists() and not (ex / "transactional").exists()


def test_dry_run_files_nothing_and_a_same_period_re_export_keeps_both_files(tmp_path):
    ex, inbox = tmp_path / "exports", tmp_path / "inbox"; ex.mkdir(); inbox.mkdir()
    make(inbox, "one.xls", b"first")
    done, _ = ib.process_folder(ex, inbox, dry_run=True)
    assert "would file" in done[0] and not (ex / "MANIFEST.tsv").exists()
    ib.process_folder(ex, inbox)
    make(inbox, "two.xls", b"second, same period")
    ib.process_folder(ex, inbox)
    files = sorted(r["file"] for r in manifest(ex))
    assert len(files) == 2 and files[0] != files[1]


def test_reports_without_a_contract_are_collected_not_listed(tmp_path):
    ex, inbox = tmp_path / "exports", tmp_path / "inbox"; ex.mkdir(); inbox.mkdir()
    make(inbox, "ERP_PURCHASE_ORDER__2026-11-19__aa.xlsx", b"stock", source="ERP_PURCHASE_ORDER", kind="state", as_of="2026-11-19",
         period_from=None, period_to=None, load=False)
    make(inbox, "x.xlsx", b"y", source="SOMETHING_ELSE", kind="snapshot", as_of="2026-11-19", load=False)
    done, problems = ib.process_folder(ex, inbox)
    assert len(done) == 1 and "collected as _collected/ERP_PURCHASE_ORDER/" in done[0]
    assert (ex / "_collected/ERP_PURCHASE_ORDER/ERP_PURCHASE_ORDER__2026-11-19__aa.xlsx").read_bytes() == b"stock"
    assert (ex / "_collected/ERP_PURCHASE_ORDER/ERP_PURCHASE_ORDER__2026-11-19__aa.xlsx.meta.json").exists()
    assert len(problems) == 1 and "may collect" in problems[0]
    assert not (ex / "MANIFEST.tsv").exists()                    # the loader never sees a collected file
    done, _ = ib.process_folder(ex, inbox)
    assert "already collected" in done[0]


def test_stock_listing_and_transit_are_filed_as_snapshots_since_2_20(tmp_path):
    ex, inbox = tmp_path / "exports", tmp_path / "inbox"; ex.mkdir(); inbox.mkdir()
    make(inbox, "s.xlsx", b"stock", source="ERP_STOCK_LISTING", kind="snapshot", as_of="2026-11-25", period_from=None, period_to=None,
         original_name="r.xlsx")
    make(inbox, "g.xlsx", b"transit", source="ERP_GOODS_IN_TRANSIT", kind="snapshot", as_of="2026-11-25", period_from=None, period_to=None,
         original_name="r.xlsx")
    done, problems = ib.process_folder(ex, inbox)
    assert not problems
    assert sorted(r["file"] for r in manifest(ex)) == ["snapshots/2026-11-25/ERP_GOODS_IN_TRANSIT__2026-11-25.xlsx",
                                                       "snapshots/2026-11-25/ERP_STOCK_LISTING__2026-11-25.xlsx"]


def test_a_master_file_goes_to_master(tmp_path):
    ex, inbox = tmp_path / "exports", tmp_path / "inbox"; ex.mkdir(); inbox.mkdir()
    make(inbox, "m.xlsx", b"master", source="ERP_ITEM_MASTER", kind="master", as_of="2026-11-16", period_from=None, period_to=None,
         original_name="Product Master List.xlsx")
    ib.process_folder(ex, inbox)
    row, = manifest(ex)
    assert row["file"] == "master/ERP_ITEM_MASTER__2026-11-16.xlsx" and row["as_of"] == "2026-11-16"


def test_a_purchase_order_file_is_filed_under_the_year_it_covers(tmp_path):
    ex, inbox = tmp_path / 'exports', tmp_path / 'inbox'; ex.mkdir(); inbox.mkdir()
    make(inbox, 'po.xlsx', b'po-last-year', source='ERP_PURCHASE_ORDER', kind='state', as_of='2026-11-16', period_from='2025-04-01', period_to='2026-03-31', original_name='po.xlsx')
    ib.process_folder(ex, inbox)
    row, = manifest(ex)
    assert row['file'] == 'state/ERP_PURCHASE_ORDER__FY2025-26.xlsx' and row['as_of'] == '2026-11-16' and row['period'].startswith('2025-04-01..2026-03-31')

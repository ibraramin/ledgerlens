from __future__ import annotations

from datetime import date
from pathlib import Path

import openpyxl
import pytest
from conftest import (
    FIXTURE_FLAT_CSV,
    FIXTURE_KV_CSV,
    FIXTURE_XLS,
    FIXTURE_XLSX,
    HOSTILE_DIR,
)

from ledgerlens.config import get_settings
from ledgerlens.pipeline.errors import PipelineError
from ledgerlens.pipeline.ingest import extract_document, parse_document, sheet_pages
from ledgerlens.pipeline.tabular import (
    _parse_amount,
    _parse_currency,
    _parse_date_value,
    parse_tabular,
)
from ledgerlens.pipeline.validate import validate_invoice


def test_xlsx_two_sheet_parsing_and_extraction() -> None:
    settings = get_settings()
    content = parse_tabular(FIXTURE_XLSX, ".xlsx", settings)
    assert content.kind == "spreadsheet"
    assert content.sheet_count == 2
    assert [sheet.name for sheet in content.sheets] == ["Invoice", "Notes"]
    # Merged range A13:C13 is filled from the top-left cell.
    assert content.sheets[0].rows[12] == ["Payment terms: Net 30"] * 3
    assert content.sheets[0].metadata["merged_cells"] == 1
    pages = sheet_pages(content)
    assert [page.source for page in pages] == ["sheet", "sheet"]
    assert "INV-XLSX-0001" in pages[0].text
    assert pages[0].width == 4.0 and pages[0].height == 13.0

    envelopes = extract_document(content, settings)
    assert len(envelopes) == 1
    data = envelopes[0]["data"]
    assert data["document_type"] == "spreadsheet_invoice"
    assert data["invoice_number"] == "INV-XLSX-0001"
    assert data["invoice_date"] == "2026-02-03"
    assert data["supplier_name"] == "Northwind Traders Ltd"
    assert data["customer_name"] == "Contoso Corp"
    assert data["currency"] == "USD"
    assert data["subtotal"] == 1600.0
    assert data["tax"] == 160.0
    assert data["total"] == 1760.0
    items = data["line_items"]
    assert [(i["description"], i["quantity"], i["unit_price"], i["amount"]) for i in items] == [
        ("Consulting Hours", 10.0, 150.0, 1500.0),
        ("Travel", 2.0, 50.0, 100.0),
    ]
    # Evidence carries spreadsheet sheet+cell references.
    assert envelopes[0]["evidence"]["invoice_number"] == [
        {"source": "spreadsheet", "sheet": "Invoice", "cell": "B1"}
    ]
    assert envelopes[0]["evidence"]["line_items.0.amount"][0]["cell"] == "D6"
    assert envelopes[0]["confidence"]["overall"] > 0.8


def test_xls_parsing_and_extraction() -> None:
    settings = get_settings()
    content = parse_tabular(FIXTURE_XLS, ".xls", settings)
    assert content.sheet_count == 1
    envelopes = extract_document(content, settings)
    data = envelopes[0]["data"]
    assert data["invoice_number"] == "INV-XLS-0002"
    assert data["invoice_date"] == "2026-02-05"
    assert data["supplier_name"] == "Legacy Supplies Inc"
    assert data["customer_name"] == "Old Town LLC"
    assert data["currency"] == "USD"
    assert data["subtotal"] == 150.0
    assert data["tax"] == 15.0
    assert data["total"] == 165.0
    assert len(data["line_items"]) == 2


def test_flat_csv_multi_record() -> None:
    settings = get_settings()
    content = parse_tabular(FIXTURE_FLAT_CSV, ".csv", settings)
    assert content.sheet_count == 1
    envelopes = extract_document(content, settings)
    assert len(envelopes) == 3
    values = [
        (
            env["data"]["invoice_number"],
            env["data"]["invoice_date"],
            env["data"]["supplier_name"],
            env["data"]["customer_name"],
            env["data"]["currency"],
            env["data"]["subtotal"],
            env["data"]["tax"],
            env["data"]["total"],
        )
        for env in envelopes
    ]
    assert values == [
        ("INV-CSV-1001", "2026-03-01", "Alpha Parts Ltd", "Beta Corp", "USD", 100.0, 10.0, 110.0),
        ("INV-CSV-1002", "2026-03-02", "Alpha Parts Ltd", "Gamma Inc", "USD", 200.0, 20.0, 220.0),
        ("INV-CSV-1003", "2026-03-03", "Delta Supplies", "Gamma Inc", "EUR", 300.0, 30.0, 330.0),
    ]
    assert envelopes[0]["evidence"]["total"][0] == {
        "source": "spreadsheet",
        "sheet": "flat_invoices",
        "cell": "H2",
    }
    assert all(env["data"]["line_items"] == [] for env in envelopes)


def test_kv_table_csv_semicolon_delimiter() -> None:
    settings = get_settings()
    content = parse_tabular(FIXTURE_KV_CSV, ".csv", settings)
    assert content.sheets[0].metadata["delimiter"] == ";"
    envelopes = extract_document(content, settings)
    assert len(envelopes) == 1
    data = envelopes[0]["data"]
    assert data["invoice_number"] == "INV-CSV-2001"
    assert data["invoice_date"] == "2026-03-04"
    assert data["supplier_name"] == "Harbor Trading Co"
    assert data["customer_name"] == "Lakeside LLC"
    assert data["currency"] == "USD"
    assert data["subtotal"] == 100.0
    assert data["tax"] == 10.0
    assert data["total"] == 110.0
    assert [
        (i["description"], i["quantity"], i["unit_price"], i["amount"])
        for i in data["line_items"]
    ] == [("Item One", 3.0, 20.0, 60.0), ("Item Two", 1.0, 40.0, 40.0)]


def test_kv_sheet_with_summary_label_row_is_not_hijacked_by_flat_scan(tmp_path: Path) -> None:
    # Regression: horizontal summary label row + values row below must not make a key/value
    # invoice sheet look like a flat table (previously invoice fields and line items vanished).
    csv_text = "\n".join(
        [
            "Invoice No:,INV-KV-9",
            "Invoice Date:,2026-04-02",
            "Supplier:,KV Supplies Ltd",
            "Customer:,KV Buyer GmbH",
            "Currency:,EUR",
            "",
            "Description,Qty,Unit Price,Amount",
            "Widget,2,50.00,100.00",
            "Service,1,20.00,20.00",
            "",
            "Subtotal:,Tax:,Total:",
            "120.00,12.00,132.00",
        ]
    ) + "\n"
    path = tmp_path / "kv_with_summary.csv"
    path.write_text(csv_text, encoding="utf-8")
    settings = get_settings()
    content = parse_tabular(path, ".csv", settings)
    envelopes = extract_document(content, settings)
    assert len(envelopes) == 1
    data = envelopes[0]["data"]
    assert data["invoice_number"] == "INV-KV-9"
    assert data["invoice_date"] == "2026-04-02"
    assert data["supplier_name"] == "KV Supplies Ltd"
    assert data["customer_name"] == "KV Buyer GmbH"
    assert data["currency"] == "EUR"
    assert data["subtotal"] == 120.0
    assert data["tax"] == 12.0
    assert data["total"] == 132.0
    assert [(i["description"], i["amount"]) for i in data["line_items"]] == [
        ("Widget", 100.0),
        ("Service", 20.0),
    ]
    # Evidence cells for paired summary labels point at the values row below.
    assert envelopes[0]["evidence"]["total"][0]["cell"] == "C12"


def test_merged_cell_caps_and_range_limit(tmp_path: Path) -> None:
    from ledgerlens.pipeline.tabular import _apply_merged, _xlsx_merged_ranges

    base = get_settings()
    # Merge area exceeding the cell budget is rejected before allocation.
    with pytest.raises(PipelineError) as huge:
        _apply_merged(
            [["x"]],
            [(1, 1, 16384, 10000)],
            base.model_copy(update={"max_columns_per_sheet": 16384}),
        )
    assert huge.value.code == "SHEET_LIMIT"

    # Merge adding cells past max_cells_per_sheet is rejected.
    with pytest.raises(PipelineError) as cells:
        _apply_merged(
            [["x"]],
            [(1, 1, 10, 20)],
            base.model_copy(update={"max_cells_per_sheet": 100}),
            existing_cells=1,
        )
    assert cells.value.code == "SHEET_LIMIT"

    # Too many merged ranges in the workbook XML -> SHEET_LIMIT.
    with pytest.raises(PipelineError) as many:
        _xlsx_merged_ranges(
            FIXTURE_XLSX, base.model_copy(update={"max_merged_ranges": 0})
        )
    assert many.value.code == "SHEET_LIMIT"

    # Column cap applies to CSV rows too.
    wide = tmp_path / "wide.csv"
    wide.write_text("a,b,c,d\n1,2,3,4\n", encoding="utf-8")
    with pytest.raises(PipelineError) as cols:
        parse_tabular(wide, ".csv", base.model_copy(update={"max_columns_per_sheet": 3}))
    assert cols.value.code == "SHEET_LIMIT"


def test_merged_cell_cumulative_work_budget_and_deadline() -> None:
    import time

    from ledgerlens.pipeline.tabular import _apply_merged

    base = get_settings()
    # Three overlapping ranges each fit under max_cells_per_sheet (200k) and add no new
    # cells, but their combined area exceeds the cumulative work budget (2x max cells).
    with pytest.raises(PipelineError) as budget:
        _apply_merged(
            [["x"]],
            [(1, 1, 256, 700), (1, 1, 256, 700), (1, 1, 256, 700)],
            base,
        )
    assert budget.value.code == "SHEET_LIMIT"
    assert "work budget" in budget.value.message

    with pytest.raises(PipelineError) as expired:
        _apply_merged(
            [["x"]],
            [(1, 1, 2, 1)],
            base,
            deadline=time.perf_counter() - 1.0,
        )
    assert expired.value.code == "TIMEOUT"


def test_parse_tabular_deadline_raises_timeout() -> None:
    import time

    with pytest.raises(PipelineError) as expired:
        parse_tabular(
            FIXTURE_XLSX,
            ".xlsx",
            get_settings(),
            deadline=time.perf_counter() - 1.0,
        )
    assert expired.value.code == "TIMEOUT"


def test_formula_without_cached_value_warns_not_executed(tmp_path: Path) -> None:
    path = tmp_path / "formula.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Invoice"
    ws.append(["Invoice No:", "INV-F-1"])
    ws.append(["Invoice Date:", "2026-04-01"])
    ws.append(["Supplier:", "Formula Co"])
    ws.append([])
    ws.append(["Description", "Qty", "Unit Price", "Amount"])
    ws.append(["Widget", 2, 10, "=B6*C6"])
    ws.append([])
    ws.append(["Subtotal:", None, None, "=D6"])
    ws.append(["Total Due:", None, None, "=D8"])
    wb.save(path)

    settings = get_settings()
    content = parse_tabular(path, ".xlsx", settings)
    sheet = content.sheets[0]
    assert any("formula_without_cached_value" in w for w in sheet.warnings)
    assert any("Invoice!D6" in w for w in sheet.warnings)
    envelopes = extract_document(content, settings)
    data = envelopes[0]["data"]
    # Uncached formula results are null; they are never invented or executed.
    assert data["subtotal"] is None
    assert data["total"] is None
    assert data["line_items"][0]["amount"] is None
    assert data["line_items"][0]["quantity"] == 2.0


def test_csv_with_utf8_bom_and_crlf(tmp_path: Path) -> None:
    path = tmp_path / "bom.csv"
    text = (
        "Invoice Number,Invoice Date,Supplier Name,Total,Currency\r\n"
        "INV-BOM-1,2026-05-01,Bom Supplies Ltd,55.00,USD\r\n"
    )
    path.write_bytes(text.encode("utf-8-sig"))
    content = parse_tabular(path, ".csv", get_settings())
    assert content.sheets[0].metadata["encoding"] == "utf-8-sig"
    envelopes = extract_document(content, get_settings())
    assert envelopes[0]["data"]["invoice_number"] == "INV-BOM-1"
    assert envelopes[0]["data"]["supplier_name"] == "Bom Supplies Ltd"
    assert envelopes[0]["data"]["total"] == 55.0
    assert envelopes[0]["data"]["currency"] == "USD"


def test_hostile_spreadsheet_errors() -> None:
    settings = get_settings()
    cases = {
        "corrupt.xlsx": "CORRUPT_FILE",
        "corrupt.xls": "CORRUPT_FILE",
        "zip_bomb.xlsx": "SHEET_LIMIT",
        "blank.xlsx": "NO_TEXT_FOUND",
        "bad_encoding.csv": "UNSUPPORTED_ENCODING",
    }
    for name, code in cases.items():
        with pytest.raises(PipelineError) as excinfo:
            parse_tabular(HOSTILE_DIR / name, Path(name).suffix, settings)
        assert excinfo.value.code == code, name

    empty_csv = HOSTILE_DIR.parent / "empty_tmp.csv"
    try:
        empty_csv.write_bytes(b"")
        with pytest.raises(PipelineError) as empty:
            parse_tabular(empty_csv, ".csv", settings)
        assert empty.value.code == "NO_TEXT_FOUND"
    finally:
        empty_csv.unlink(missing_ok=True)


def test_configurable_caps(tmp_path: Path) -> None:
    base = get_settings()
    # row cap
    rows_settings = base.model_copy(update={"max_rows_per_sheet": 2})
    with pytest.raises(PipelineError) as rows:
        parse_tabular(FIXTURE_FLAT_CSV, ".csv", rows_settings)
    assert rows.value.code == "SHEET_LIMIT"
    # sheet cap
    sheet_settings = base.model_copy(update={"max_sheets": 1})
    with pytest.raises(PipelineError) as sheets:
        parse_tabular(FIXTURE_XLSX, ".xlsx", sheet_settings)
    assert sheets.value.code == "SHEET_LIMIT"
    # cell cap
    cell_settings = base.model_copy(update={"max_cells_per_sheet": 3})
    with pytest.raises(PipelineError) as cells:
        parse_tabular(FIXTURE_FLAT_CSV, ".csv", cell_settings)
    assert cells.value.code == "SHEET_LIMIT"
    # record cap
    content = parse_tabular(FIXTURE_FLAT_CSV, ".csv", base)
    record_settings = base.model_copy(update={"max_records_per_document": 2})
    with pytest.raises(PipelineError) as records:
        extract_document(content, record_settings)
    assert records.value.code == "SHEET_LIMIT"


def test_sheet_without_invoice_layout_yields_empty_envelope_not_invented(tmp_path: Path) -> None:
    settings = get_settings()
    path = tmp_path / "notes.csv"
    path.write_text("Fruit,Color\nApple,Red\nBanana,Yellow\n", encoding="utf-8")
    content = parse_document(path, ".csv", settings)
    envelopes = extract_document(content, settings)
    assert len(envelopes) == 1
    data = envelopes[0]["data"]
    assert data["document_type"] in ("other", "unknown")
    assert data["invoice_number"] is None
    assert data["total"] is None
    assert data["line_items"] == []
    assert envelopes[0]["confidence"]["overall"] == 0.0


def test_value_parsers() -> None:
    assert _parse_amount("$1,320.00") == 1320.0
    assert _parse_amount("(1,200.50)") == -1200.5
    assert _parse_amount("EUR 300") == 300.0
    assert _parse_amount("not money") is None
    assert _parse_amount(12.345) == 12.35
    # European formatting (dot thousands, comma decimal) must not be silently misparsed.
    assert _parse_amount("1.234,56") == 1234.56
    assert _parse_amount("1.234,56 EUR") == 1234.56
    assert _parse_amount("(1.234,56)") == -1234.56
    assert _parse_amount("12,50") == 12.5
    assert _parse_amount("1,234") == 1234.0
    assert _parse_amount("1,234,567.89") == 1234567.89
    assert _parse_currency("USD") == "USD"
    assert _parse_currency("$") == "USD"
    assert _parse_currency("€") == "EUR"
    assert _parse_currency("dollars") is None
    # Full ISO 4217 codes are accepted, unknown 3-letter tokens become None (not kept).
    assert _parse_currency("TWD") == "TWD"
    assert _parse_currency("HKD") == "HKD"
    assert _parse_currency("KRW") == "KRW"
    assert _parse_currency("twd") == "TWD"
    assert _parse_currency("XYZ") is None
    assert _parse_currency("ZZZ") is None
    # Lowercase English words must not collide with ISO codes in free-text cells.
    assert _parse_currency("all taxes") is None
    assert _parse_currency("try this top pen") is None
    assert _parse_date_value("2026-01-15") == "2026-01-15"
    assert _parse_date_value("01/15/2026") == "2026-01-15"
    assert _parse_date_value("15 Jan 2026") == "2026-01-15"
    assert _parse_date_value("2026-01-15T10:30:00") == "2026-01-15"
    assert _parse_date_value("not a date") is None


def test_tabular_iso_currency_codes_do_not_raise_invalid_format(tmp_path: Path) -> None:
    # Regression: real-world ISO 4217 codes such as TWD/HKD/KRW must survive the tabular
    # parser and validate cleanly; nonsense 3-letter tokens must be dropped to None.
    path = tmp_path / "iso_currencies.csv"
    rows = [
        "Invoice Number,Invoice Date,Supplier Name,Customer Name,Currency,Subtotal,Tax,Total",
        "INV-ISO-1,2026-03-01,Taipei Supplies,Contoso,TWD,100.00,10.00,110.00",
        "INV-ISO-2,2026-03-02,Harbour Supplies,Contoso,HKD,200.00,20.00,220.00",
        "INV-ISO-3,2026-03-03,Han River Supplies,Contoso,KRW,300.00,30.00,330.00",
        "INV-ISO-4,2026-03-04,Mystery Supplies,Contoso,XYZ,400.00,40.00,440.00",
    ]
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    content = parse_tabular(path, ".csv", get_settings())
    envelopes = extract_document(content, get_settings())
    assert [env["data"]["invoice_number"] for env in envelopes] == [
        "INV-ISO-1",
        "INV-ISO-2",
        "INV-ISO-3",
        "INV-ISO-4",
    ]
    for env, expected in zip(envelopes, ["TWD", "HKD", "KRW", None], strict=True):
        data = env["data"]
        assert data["currency"] == expected
        findings = validate_invoice(data, today=date(2026, 12, 26))
        codes = {f.rule_code for f in findings}
        assert "INVALID_FIELD_FORMAT" not in codes
        assert all(f.severity != "error" for f in findings)
        if expected is None:
            assert "CURRENCY_MISSING" in codes

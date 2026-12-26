"""Spreadsheet ingestion + invoice-like layout extraction (Plan 2).

Formats: XLSX (openpyxl read_only/data_only, merged cells via workbook XML, formula-without-
cached-value warnings), XLS (xlrd) and CSV (encoding + delimiter sniffing). Every reader enforces
configurable caps and maps failures to the stable error taxonomy (``CORRUPT_FILE``,
``SHEET_LIMIT``, ``NO_TEXT_FOUND``, ``UNSUPPORTED_ENCODING``).

Layout detection:
- **Flat table** — header row of canonical column labels; every following row is one record
  (multi-record). Optional line-item columns add one line item per row.
- **Key-value header + line-item table** — label/value pairs in the header/summary rows plus a
  line-item table (Description/Qty/Unit Price/Amount). One record per sheet.

Extraction is deterministic and strict: unmapped cells are ignored, missing fields stay ``null``
(never invented), and every non-null value carries evidence ``{source: spreadsheet, sheet, cell}``.
"""

from __future__ import annotations

import csv
import io
import logging
import posixpath
import re
import time
import zipfile
from collections.abc import Callable
from datetime import date, datetime
from datetime import time as dt_time
from decimal import Decimal
from itertools import zip_longest
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

import charset_normalizer
import openpyxl
import xlrd

from ..config import Settings
from .content import DocumentContent, Sheet
from .deterministic import CURRENCY_CODES, CURRENCY_SYMBOLS, parse_date
from .errors import PipelineError

logger = logging.getLogger(__name__)


def _check_deadline(deadline: float | None) -> None:
    if deadline is not None and time.perf_counter() > deadline:
        raise PipelineError("TIMEOUT", "Document processing exceeded the configured timeout")

# --------------------------------------------------------------------------- synonyms

FIELD_SYNONYMS: dict[str, tuple[str, ...]] = {
    "invoice_number": (
        "invoice no", "invoice number", "invoice #", "invoice", "inv no", "inv #", "inv",
        "document number", "document no", "doc no", "bill no", "reference no", "reference",
        "ref no", "ref", "receipt no", "receipt number", "invoice num",
    ),
    "invoice_date": (
        "invoice date", "date", "bill date", "issue date", "dated", "document date",
        "date of issue", "date billed",
    ),
    "due_date": ("due date", "payment due", "due"),
    "supplier_name": (
        "supplier", "supplier name", "vendor", "vendor name", "seller", "bill from",
        "billed from", "from", "company", "company name", "merchant", "issued by",
    ),
    "supplier_address": ("supplier address", "bill from address", "from address"),
    "supplier_tax_id": (
        "supplier tax id", "tax id", "tax number", "vat number", "gst number", "vat no", "gst no",
    ),
    "customer_name": (
        "customer", "customer name", "buyer", "buyer name", "client", "client name", "bill to",
        "billed to", "sold to", "ship to", "ship to name", "invoice to",
    ),
    "customer_address": (
        "customer address", "bill to address", "billing address", "ship to address"
    ),
    "currency": ("currency", "curr", "ccy"),
    "subtotal": (
        "subtotal", "sub total", "net amount", "net total", "net", "total before tax",
        "taxable amount",
    ),
    "tax": (
        "tax", "tax amount", "vat", "vat amount", "gst", "gst amount", "sales tax", "hst",
        "hst amount", "pst",
    ),
    "total": (
        "total", "grand total", "total due", "amount due", "invoice total", "total amount",
        "balance due", "total payable",
    ),
}

_LINE_ITEM_SYNONYMS: dict[str, tuple[str, ...]] = {
    "description": (
        "description", "item", "item description", "product", "service", "details",
        "particulars", "line item",
    ),
    "quantity": ("qty", "quantity", "units"),
    "unit_price": ("unit price", "price", "rate", "unit rate"),
    "amount": ("amount", "line total", "total", "extended price", "price total"),
    "tax_rate": ("tax rate", "tax %", "tax percent"),
}

CANONICAL_FIELDS: tuple[str, ...] = (
    "invoice_number", "invoice_date", "due_date", "supplier_name", "supplier_address",
    "supplier_tax_id", "customer_name", "customer_address", "currency", "subtotal", "tax", "total",
)


def _norm_label(value: str) -> str:
    text = value.replace("\u00a0", " ").lower().strip()
    text = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", text)
    text = re.sub(r"[\n\r\t]+", " ", text)
    text = text.replace("_", " ").replace("-", " ")
    text = re.sub(r"[.:,;]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


_FIELD_BY_SYNONYM: dict[str, str] = {
    _norm_label(syn): field for field, syns in FIELD_SYNONYMS.items() for syn in syns
}
_LINE_ITEM_BY_SYNONYM: dict[str, str] = {
    _norm_label(syn): field for field, syns in _LINE_ITEM_SYNONYMS.items() for syn in syns
}
_SUMMARY_LABELS = {"subtotal", "tax", "total", "currency", "due_date"}


def _canonical_label(text: str) -> str | None:
    return _FIELD_BY_SYNONYM.get(_norm_label(text))


def _split_label_value(cell: Any) -> tuple[str | None, str | None]:
    """Return (canonical_field, inline_value) for a label cell such as ``Invoice No: X``."""
    if not isinstance(cell, str):
        return None, None
    text = cell.strip()
    if not text:
        return None, None
    if ":" in text:
        left, right = text.split(":", 1)
        canon = _canonical_label(left)
        if canon:
            value = right.strip()
            return canon, (value if value else None)
        return None, None
    canon = _canonical_label(text)
    if canon:
        return canon, None
    return None, None


def _line_item_field(cell: Any) -> str | None:
    if not isinstance(cell, str):
        return None
    text = cell.strip()
    if not text:
        return None
    if ":" in text:
        text = text.split(":", 1)[0]
    return _LINE_ITEM_BY_SYNONYM.get(_norm_label(text))


# --------------------------------------------------------------------------- value parsing


def _parse_text(value: Any) -> str | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, float):
        if value != value:  # NaN guard
            return None
        if value.is_integer():
            return str(int(value))
        return str(value).strip() or None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = str(value).strip()
    return text or None


_CURRENCY_TOKENS = ("US$", "CA$", "AU$", "USD", "EUR", "GBP", "INR", "BDT", "CAD", "AUD",
                    "JPY", "CNY", "CHF", "SGD", "$", "€", "£", "₹", "৳", "¥")


def _normalize_numeric_text(text: str) -> str | None:
    """Normalize US and European grouping/decimal separators to a plain decimal string.

    - "1,234.56" -> "1234.56" (comma thousands)
    - "1.234,56" -> "1234.56" (dot thousands, comma decimal)
    - "12,50" -> "12.50" (comma decimal, no dot)
    - "1,234" -> "1234" (grouped thousands, no dot/decimal part)
    Returns None when the text is not a valid number.
    """
    cleaned = text
    for token in _CURRENCY_TOKENS:
        cleaned = cleaned.replace(token, " ")
    cleaned = re.sub(r"\s+", "", cleaned).replace("\u00a0", "")
    if not cleaned:
        return None
    has_dot = "." in cleaned
    has_comma = "," in cleaned
    if has_dot and has_comma:
        if cleaned.rfind(",") > cleaned.rfind("."):
            cleaned = cleaned.replace(".", "").replace(",", ".")  # European
        else:
            cleaned = cleaned.replace(",", "")  # US
    elif has_comma:
        if re.fullmatch(r"[-+]?\d{1,3}(?:,\d{3})+", cleaned):
            cleaned = cleaned.replace(",", "")  # grouped thousands
        elif re.fullmatch(r"[-+]?\d+,\d+", cleaned) and cleaned.count(",") == 1:
            cleaned = cleaned.replace(",", ".")  # decimal comma
        else:
            return None
    if not re.fullmatch(r"[-+]?\d+(?:\.\d+)?", cleaned):
        return None
    return cleaned


def _parse_amount(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float, Decimal)):
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        if number != number or number in (float("inf"), float("-inf")):
            return None
        return round(number, 2)
    text = str(value).strip()
    if not text:
        return None
    negative = text.startswith("(") and text.endswith(")")
    if negative:
        text = text[1:-1].strip()
    normalized = _normalize_numeric_text(text)
    if normalized is None:
        return None
    try:
        number = float(normalized)
    except ValueError:
        return None
    if negative:
        number = -abs(number)
    return round(number, 2)


def _parse_qty(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float, Decimal)):
        try:
            return round(float(value), 4)
        except (TypeError, ValueError):
            return None
    normalized = _normalize_numeric_text(str(value).strip())
    if normalized is None:
        return None
    try:
        return round(float(normalized), 4)
    except ValueError:
        return None


def _parse_rate(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float, Decimal)):
        return round(float(value), 4)
    normalized = _normalize_numeric_text(str(value).strip().replace("%", ""))
    if normalized is None:
        return None
    try:
        return round(float(normalized), 4)
    except ValueError:
        return None


def _parse_date_value(value: Any) -> str | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float):
        return None
    text = str(value).strip()
    if not text:
        return None
    head = text.split("T", 1)[0].split(" ", 1)[0]
    parsed = parse_date(head)
    if parsed:
        return parsed
    return parse_date(text)


def _parse_currency(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    upper = text.upper()
    if len(upper) == 3 and upper.isalpha() and upper in CURRENCY_CODES:
        return upper
    for symbol, code in CURRENCY_SYMBOLS.items():
        if symbol in text:
            return code
    for code in CURRENCY_CODES:
        # Match against the original text case-sensitively so lowercase English words
        # are not mistaken for ISO codes; the whole-cell token check above handles case.
        if re.search(rf"\b{code}\b", text):
            return code
    return None


_FIELD_PARSERS: dict[str, Callable[[Any], Any]] = {
    "invoice_number": _parse_text,
    "invoice_date": _parse_date_value,
    "due_date": _parse_date_value,
    "supplier_name": _parse_text,
    "supplier_address": _parse_text,
    "supplier_tax_id": _parse_text,
    "customer_name": _parse_text,
    "customer_address": _parse_text,
    "currency": _parse_currency,
    "subtotal": _parse_amount,
    "tax": _parse_amount,
    "total": _parse_amount,
}


def _col_letter(index_1based: int) -> str:
    letters = ""
    n = index_1based
    while n > 0:
        n, rem = divmod(n - 1, 26)
        letters = chr(65 + rem) + letters
    return letters


def _cell_ref(row_idx0: int, col_idx0: int) -> str:
    return f"{_col_letter(col_idx0 + 1)}{row_idx0 + 1}"


def _is_empty_row(row: list[Any]) -> bool:
    for cell in row:
        if cell is None:
            continue
        if isinstance(cell, str) and not cell.strip():
            continue
        return False
    return True


# --------------------------------------------------------------------------- readers


def _xlsx_merged_ranges(
    path: Path,
    settings: Settings,
    max_bytes: int = 5 * 1024 * 1024,
    deadline: float | None = None,
) -> dict[str, list[tuple[int, int, int, int]]]:
    """Read merged-cell ranges from worksheet XML with streaming parse + caps."""
    result: dict[str, list[tuple[int, int, int, int]]] = {}
    try:
        if path.stat().st_size > max_bytes:
            return result
        with zipfile.ZipFile(path) as zf:
            for required in ("xl/workbook.xml", "xl/_rels/workbook.xml.rels"):
                try:
                    info = zf.getinfo(required)
                except KeyError:
                    return result
                if info.file_size > 2 * 1024 * 1024:
                    raise PipelineError("SHEET_LIMIT", "Workbook metadata is too large")
            workbook_root = ElementTree.fromstring(zf.read("xl/workbook.xml"))
            rels_root = ElementTree.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
            rel_map: dict[str, str] = {}
            for el in rels_root.iter():
                if el.tag.endswith("}Relationship"):
                    rel_map[el.attrib.get("Id", "")] = el.attrib.get("Target", "")
            entries: list[tuple[str, str]] = []
            for el in workbook_root.iter():
                if el.tag.endswith("}sheet"):
                    name = el.attrib.get("name", "")
                    rid = ""
                    for key, val in el.attrib.items():
                        if key.endswith("}id") or key == "r:id":
                            rid = val
                            break
                    if name and rid:
                        entries.append((name, rid))
            total_ranges = 0
            for name, rid in entries:
                target = rel_map.get(rid, "")
                if not target:
                    continue
                part = (
                    target.lstrip("/") if target.startswith("/") else posixpath.join("xl", target)
                )
                part = posixpath.normpath(part)
                ranges: list[tuple[int, int, int, int]] = []
                try:
                    handle = zf.open(part)
                except KeyError:
                    continue
                with handle:
                    parser = ElementTree.iterparse(handle, events=("end",))
                    for element_count, (_event, el) in enumerate(parser, start=1):
                        if element_count % 5000 == 0:
                            _check_deadline(deadline)
                        if el.tag.endswith("}mergeCell"):
                            ref = el.attrib.get("ref")
                            if ref:
                                try:
                                    bounds = openpyxl.utils.cell.range_boundaries(ref)
                                except Exception:  # noqa: BLE001 - malformed ref ignored
                                    bounds = None
                                if bounds is not None:
                                    min_col, min_row, max_col, max_row = bounds
                                    total_ranges += 1
                                    if total_ranges > settings.max_merged_ranges:
                                        raise PipelineError(
                                            "SHEET_LIMIT",
                                            "Workbook has too many merged cell ranges",
                                        )
                                    ranges.append(
                                        (
                                            int(min_col),
                                            int(min_row),
                                            int(max_col),
                                            int(max_row),
                                        )
                                    )
                        el.clear()
                if ranges:
                    result[name] = ranges
    except PipelineError:
        raise
    except Exception:  # noqa: BLE001 - merged cells are best effort for odd XML
        return {}
    return result


def _apply_merged(
    rows: list[list[Any]],
    ranges: list[tuple[int, int, int, int]],
    settings: Settings,
    existing_cells: int = 0,
    deadline: float | None = None,
) -> None:
    added = 0
    # Cumulative work budget across overlapping ranges bounds CPU even when every individual
    # range fits under max_cells_per_sheet and adds no new cells.
    visited = 0
    work_budget = max(1, settings.max_cells_per_sheet * 2)
    _check_deadline(deadline)
    for min_col, min_row, max_col, max_row in ranges:
        _check_deadline(deadline)
        if max_col > settings.max_columns_per_sheet:
            raise PipelineError(
                "SHEET_LIMIT",
                f"Sheet exceeds {settings.max_columns_per_sheet} columns",
            )
        area = (max_row - min_row + 1) * (max_col - min_col + 1)
        if area > settings.max_cells_per_sheet:
            raise PipelineError(
                "SHEET_LIMIT", "Merged cell range exceeds the configured cell limit"
            )
        visited += area
        if visited > work_budget:
            raise PipelineError(
                "SHEET_LIMIT", "Merged cell ranges exceed the configured work budget"
            )
        r0, c0 = min_row - 1, min_col - 1
        if r0 < 0 or r0 >= len(rows) or c0 < 0 or c0 >= len(rows[r0]):
            continue
        value = rows[r0][c0]
        if value is None:
            continue
        for r in range(r0, min(max_row, len(rows))):
            _check_deadline(deadline)
            row = rows[r]
            for c in range(c0, max_col):
                while len(row) <= c:
                    if c + 1 > settings.max_columns_per_sheet:
                        raise PipelineError(
                            "SHEET_LIMIT",
                            f"Sheet exceeds {settings.max_columns_per_sheet} columns",
                        )
                    row.append(None)
                if row[c] is None:
                    row[c] = value
                    added += 1
                    if existing_cells + added > settings.max_cells_per_sheet:
                        raise PipelineError(
                            "SHEET_LIMIT",
                            f"Sheet exceeds {settings.max_cells_per_sheet} cells",
                        )


def _xlsx_value(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dt_time):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return str(value)


def _zip_guard(path: Path, settings: Settings) -> None:
    try:
        with zipfile.ZipFile(path) as zf:
            infos = zf.infolist()
            if len(infos) > settings.max_zip_entries:
                raise PipelineError(
                    "SHEET_LIMIT",
                    f"Workbook has {len(infos)} archive entries; max {settings.max_zip_entries}",
                )
            total = 0
            limit = settings.max_xlsx_uncompressed_mb * 1024 * 1024
            for info in infos:
                total += int(info.file_size)
                if total > limit:
                    raise PipelineError(
                        "SHEET_LIMIT",
                        "Workbook uncompressed size exceeds the configured limit",
                    )
                if (
                    info.compress_size > 0
                    and info.file_size > 1024 * 1024
                    and info.file_size / info.compress_size > settings.max_zip_ratio
                ):
                    raise PipelineError(
                        "SHEET_LIMIT", "Workbook compression ratio exceeds the configured limit"
                    )
            if "xl/workbook.xml" not in set(zf.namelist()):
                raise PipelineError("CORRUPT_FILE", "XLSX archive has no workbook part")
    except zipfile.BadZipFile as exc:
        logger.debug("Corrupt XLSX archive: %s", exc)
        raise PipelineError("CORRUPT_FILE", "Corrupt XLSX archive") from exc
    except PipelineError:
        raise
    except OSError as exc:
        logger.debug("Could not read XLSX archive: %s", exc)
        raise PipelineError("CORRUPT_FILE", "Could not read XLSX archive") from exc


def _load_xlsx(
    path: Path,
    settings: Settings,
    deadline: float | None = None,
    on_sheet: Callable[[int, int], None] | None = None,
) -> list[Sheet]:
    _zip_guard(path, settings)
    _check_deadline(deadline)
    merged = _xlsx_merged_ranges(path, settings, deadline=deadline)
    try:
        wb_values = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001 - corrupt workbook boundary
        logger.debug("Could not open XLSX workbook: %s", exc)
        raise PipelineError("CORRUPT_FILE", "Could not open XLSX workbook") from exc
    try:
        names = list(wb_values.sheetnames)
        if len(names) > settings.max_sheets:
            raise PipelineError(
                "SHEET_LIMIT", f"Workbook has {len(names)} sheets; max {settings.max_sheets}"
            )
        wb_formulas = openpyxl.load_workbook(path, read_only=True, data_only=False)
        try:
            sheets: list[Sheet] = []
            for name in names:
                _check_deadline(deadline)
                ws_values = wb_values[name]
                ws_formulas = wb_formulas[name]
                rows: list[list[Any]] = []
                warnings: list[str] = []
                formula_count = 0
                cell_count = 0
                max_cols = 0
                value_iter = ws_values.iter_rows(values_only=True)
                formula_iter = ws_formulas.iter_rows(values_only=True)
                for row_idx, (vrow, frow) in enumerate(
                    zip_longest(value_iter, formula_iter), start=1
                ):
                    if row_idx % 128 == 0:
                        _check_deadline(deadline)
                    if row_idx > settings.max_rows_per_sheet:
                        raise PipelineError(
                            "SHEET_LIMIT",
                            f"Sheet '{name}' exceeds {settings.max_rows_per_sheet} rows",
                        )
                    vrow = tuple(vrow or ())
                    frow = tuple(frow or ())
                    for c_idx, fval in enumerate(frow):
                        if (
                            isinstance(fval, str)
                            and fval.startswith("=")
                            and (c_idx >= len(vrow) or vrow[c_idx] is None)
                        ):
                            if formula_count < 20:
                                warnings.append(
                                    "formula_without_cached_value:"
                                    f"{name}!{_cell_ref(row_idx - 1, c_idx)}"
                                )
                            formula_count += 1
                    cells = [_xlsx_value(v) for v in vrow]
                    while cells and cells[-1] is None:
                        cells.pop()
                    if len(cells) > settings.max_columns_per_sheet:
                        raise PipelineError(
                            "SHEET_LIMIT",
                            f"Sheet '{name}' exceeds {settings.max_columns_per_sheet} columns",
                        )
                    cell_count += sum(1 for cell in cells if cell is not None)
                    if cell_count > settings.max_cells_per_sheet:
                        raise PipelineError(
                            "SHEET_LIMIT",
                            f"Sheet '{name}' exceeds {settings.max_cells_per_sheet} cells",
                        )
                    max_cols = max(max_cols, len(cells))
                    rows.append(cells)
                while rows and not rows[-1]:
                    rows.pop()
                sheet_ranges = merged.get(name, [])
                if sheet_ranges:
                    _apply_merged(
                        rows,
                        sheet_ranges,
                        settings,
                        existing_cells=cell_count,
                        deadline=deadline,
                    )
                if formula_count > 20:
                    warnings.append(
                        f"formula_without_cached_value:+{formula_count - 20} more"
                    )
                sheets.append(
                    Sheet(
                        name=name,
                        rows=rows,
                        warnings=warnings,
                        metadata={
                            "merged_cells": len(sheet_ranges),
                            "formula_warnings": formula_count,
                            "row_count": len(rows),
                            "col_count": max_cols,
                        },
                    )
                )
                if on_sheet is not None:
                    on_sheet(len(sheets), len(names))
            return sheets
        finally:
            wb_formulas.close()
    except PipelineError:
        raise
    except Exception as exc:  # noqa: BLE001 - corrupt/unsupported workbook structure
        logger.debug("Could not read XLSX workbook: %s", exc)
        raise PipelineError("CORRUPT_FILE", "Could not read XLSX workbook") from exc
    finally:
        wb_values.close()


_XL_CELL_EMPTY = 0
_XL_CELL_TEXT = 1
_XL_CELL_NUMBER = 2
_XL_CELL_DATE = 3
_XL_CELL_BOOLEAN = 4
_XL_CELL_ERROR = 5


def _xls_value(cell: Any, datemode: int) -> Any:
    ctype = int(cell.ctype)
    if ctype in (_XL_CELL_EMPTY, _XL_CELL_ERROR):
        return None
    if ctype == _XL_CELL_TEXT:
        text = str(cell.value)
        return text if text.strip() else None
    if ctype == _XL_CELL_NUMBER:
        value = float(cell.value)
        return value
    if ctype == _XL_CELL_DATE:
        try:
            converted = xlrd.xldate_as_datetime(cell.value, datemode)
            return converted.isoformat()
        except Exception:  # noqa: BLE001 - invalid serial date stays raw number
            return None
    if ctype == _XL_CELL_BOOLEAN:
        return bool(cell.value)
    return str(cell.value) if cell.value is not None else None


def _load_xls(
    path: Path,
    settings: Settings,
    deadline: float | None = None,
    on_sheet: Callable[[int, int], None] | None = None,
) -> list[Sheet]:
    try:
        book = xlrd.open_workbook(str(path), on_demand=True)
    except Exception as exc:  # noqa: BLE001 - corrupt/encrypted OLE workbook
        logger.debug("Could not open XLS workbook: %s", exc)
        raise PipelineError("CORRUPT_FILE", "Could not open XLS workbook") from exc
    try:
        if book.nsheets > settings.max_sheets:
            raise PipelineError(
                "SHEET_LIMIT", f"Workbook has {book.nsheets} sheets; max {settings.max_sheets}"
            )
        sheets: list[Sheet] = []
        for sheet_index in range(book.nsheets):
            _check_deadline(deadline)
            sheet = book.sheet_by_index(sheet_index)
            if sheet.nrows > settings.max_rows_per_sheet:
                raise PipelineError(
                    "SHEET_LIMIT",
                    f"Sheet '{sheet.name}' exceeds {settings.max_rows_per_sheet} rows",
                )
            if sheet.ncols > settings.max_columns_per_sheet:
                raise PipelineError(
                    "SHEET_LIMIT",
                    f"Sheet '{sheet.name}' exceeds {settings.max_columns_per_sheet} columns",
                )
            rows: list[list[Any]] = []
            cell_count = 0
            for r in range(sheet.nrows):
                if r % 128 == 0:
                    _check_deadline(deadline)
                row = [_xls_value(sheet.cell(r, c), book.datemode) for c in range(sheet.ncols)]
                while row and row[-1] is None:
                    row.pop()
                cell_count += sum(1 for cell in row if cell is not None)
                if cell_count > settings.max_cells_per_sheet:
                    raise PipelineError(
                        "SHEET_LIMIT",
                        f"Sheet '{sheet.name}' exceeds {settings.max_cells_per_sheet} cells",
                    )
                rows.append(row)
            while rows and not rows[-1]:
                rows.pop()
            # merged_cells is available when formatting_info=True; not loaded (on_demand caps RAM)
            sheets.append(Sheet(name=str(sheet.name), rows=rows))
            if on_sheet is not None:
                on_sheet(len(sheets), book.nsheets)
        return sheets
    except PipelineError:
        raise
    except Exception as exc:  # noqa: BLE001 - corrupt sheet data
        logger.debug("Could not read XLS workbook: %s", exc)
        raise PipelineError("CORRUPT_FILE", "Could not read XLS workbook") from exc
    finally:
        book.release_resources()


def _sniff_delimiter(text: str, sample_lines: int = 20) -> str:
    head = "\n".join(text.splitlines()[:sample_lines])
    try:
        return str(csv.Sniffer().sniff(head, delimiters=",;\t|").delimiter)
    except csv.Error:
        pass
    first = next((line for line in text.splitlines() if line.strip()), "")
    counts = {delimiter: first.count(delimiter) for delimiter in (",", ";", "\t", "|")}
    best = max(counts, key=lambda key: counts[key])
    return best if counts[best] > 0 else ","


def _decode_csv_bytes(raw: bytes) -> str | None:
    """Decode CSV bytes: BOM-aware fast paths, then charset-normalizer."""
    if raw.startswith(b"\xef\xbb\xbf"):
        try:
            return raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            return None
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try:
            return raw.decode("utf-16")
        except UnicodeDecodeError:
            return None
    try:
        best = charset_normalizer.from_bytes(raw).best()
    except Exception:  # noqa: BLE001 - detection failure -> encoding error
        return None
    if best is None:
        return None
    try:
        return str(best)
    except Exception:  # noqa: BLE001
        return None


def _load_csv(
    path: Path,
    settings: Settings,
    deadline: float | None = None,
    on_sheet: Callable[[int, int], None] | None = None,
) -> list[Sheet]:
    _check_deadline(deadline)
    raw = path.read_bytes()
    if not raw.strip():
        raise PipelineError("NO_TEXT_FOUND", "CSV file has no content")
    text = _decode_csv_bytes(raw)
    if text is None:
        raise PipelineError("UNSUPPORTED_ENCODING", "Could not detect a text encoding for CSV")
    if not text.strip():
        raise PipelineError("NO_TEXT_FOUND", "CSV file has no content")
    sample = text[:4096]
    controls = sum(1 for ch in sample if ord(ch) < 32 and ch not in "\r\n\t")
    if controls > max(2, int(len(sample) * 0.02)) or "\ufffd" in sample:
        raise PipelineError("UNSUPPORTED_ENCODING", "CSV content is not decodable text")

    delimiter = _sniff_delimiter(text)
    rows: list[list[Any]] = []
    cell_count = 0
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    for row_count, raw_row in enumerate(reader, start=1):
        if row_count % 256 == 0:
            _check_deadline(deadline)
        if row_count > settings.max_rows_per_sheet:
            raise PipelineError(
                "SHEET_LIMIT", f"CSV exceeds {settings.max_rows_per_sheet} rows"
            )
        if len(raw_row) > settings.max_columns_per_sheet:
            raise PipelineError(
                "SHEET_LIMIT", f"CSV exceeds {settings.max_columns_per_sheet} columns"
            )
        row: list[Any] = [cell.strip() if isinstance(cell, str) and cell.strip() else None
                          for cell in raw_row]
        while row and row[-1] is None:
            row.pop()
        cell_count += sum(1 for cell in row if cell is not None)
        if cell_count > settings.max_cells_per_sheet:
            raise PipelineError(
                "SHEET_LIMIT", f"CSV exceeds {settings.max_cells_per_sheet} cells"
            )
        rows.append(row)
    while rows and not rows[-1]:
        rows.pop()
    while rows and not rows[0]:
        rows.pop(0)
    if not rows:
        raise PipelineError("NO_TEXT_FOUND", "CSV file has no rows")
    encoding = "utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else (
        "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "charset-normalizer"
    )
    if on_sheet is not None:
        on_sheet(1, 1)
    return [
        Sheet(
            name=path.stem or "csv",
            rows=rows,
            metadata={
                "delimiter": delimiter,
                "encoding": encoding,
                "row_count": len(rows),
            },
        )
    ]


def parse_tabular(
    path: Path | str,
    extension: str,
    settings: Settings,
    *,
    deadline: float | None = None,
    on_sheet: Callable[[int, int], None] | None = None,
) -> DocumentContent:
    """Parse an XLSX/XLS/CSV file into a spreadsheet ``DocumentContent``."""
    path = Path(path)
    ext = extension.lower().lstrip(".")
    if ext == "xlsx":
        sheets = _load_xlsx(path, settings, deadline, on_sheet)
    elif ext == "xls":
        sheets = _load_xls(path, settings, deadline, on_sheet)
    elif ext == "csv":
        sheets = _load_csv(path, settings, deadline, on_sheet)
    else:
        raise PipelineError("UNSUPPORTED_TYPE", f"Unsupported spreadsheet type '.{ext}'")

    if not any(any(not _is_empty_row(row) for row in sheet.rows) for sheet in sheets):
        raise PipelineError("NO_TEXT_FOUND", "Workbook contains no data")
    warnings = [warning for sheet in sheets for warning in sheet.warnings]
    return DocumentContent(
        page_count=0,
        pages=[],
        kind="spreadsheet",
        sheets=sheets,
        has_text_layer=False,
        ocr_used=False,
        quality_score=None,
        sheet_count=len(sheets),
        warnings=warnings,
        metadata={
            "format": ext,
            "sheet_names": [sheet.name for sheet in sheets],
            "row_counts": {sheet.name: len(sheet.rows) for sheet in sheets},
        },
    )


# --------------------------------------------------------------------------- extraction


class _RecordBuilder:
    def __init__(self) -> None:
        self.data: dict[str, Any] = {
            "document_type": "spreadsheet_invoice",
            "invoice_number": None,
            "invoice_date": None,
            "due_date": None,
            "supplier_name": None,
            "supplier_address": None,
            "supplier_tax_id": None,
            "customer_name": None,
            "customer_address": None,
            "currency": None,
            "subtotal": None,
            "tax": None,
            "total": None,
            "line_items": [],
        }
        self.confidence: dict[str, float] = {
            field: 0.0 for field in (*CANONICAL_FIELDS, "line_items")
        }
        self.evidence: dict[str, list[dict[str, Any]]] = {}
        self.line_item_confidence: list[dict[str, float]] = []
        self.warnings: list[str] = []

    def has_any_value(self) -> bool:
        if self.data["line_items"]:
            return True
        return any(self.data.get(field) is not None for field in CANONICAL_FIELDS)

    def set_field(
        self, field: str, value: Any, sheet_name: str, cell: str, confidence: float = 0.95
    ) -> None:
        if self.data.get(field) is not None:
            return  # first occurrence wins (header values before summary duplicates)
        self.data[field] = value
        self.confidence[field] = confidence
        self.evidence[field] = [{"source": "spreadsheet", "sheet": sheet_name, "cell": cell}]

    def set_parsed(
        self, field: str, raw: Any, sheet_name: str, cell: str, confidence: float = 0.95
    ) -> None:
        parser = _FIELD_PARSERS.get(field)
        if parser is None:
            return
        value = parser(raw)
        if value is None:
            return
        self.set_field(field, value, sheet_name, cell, confidence)

    def add_line_item(
        self,
        item: dict[str, Any],
        sheet_name: str,
        evidence_cells: dict[str, str],
        confidence: dict[str, float],
    ) -> None:
        index = len(self.data["line_items"])
        line = {
            "line_no": index + 1,
            "description": item.get("description"),
            "quantity": item.get("quantity"),
            "unit_price": item.get("unit_price"),
            "tax_rate": item.get("tax_rate"),
            "amount": item.get("amount"),
        }
        self.data["line_items"].append(line)
        self.line_item_confidence.append(dict(confidence))
        self.confidence["line_items"] = 0.9
        for field, cell in evidence_cells.items():
            self.evidence[f"line_items.{index}.{field}"] = [
                {"source": "spreadsheet", "sheet": sheet_name, "cell": cell}
            ]

    def envelope(self) -> dict[str, Any]:
        present = [value for value in self.confidence.values() if value > 0]
        overall = round(sum(present) / len(present), 3) if present else 0.0
        confidence = dict(self.confidence)
        confidence["overall"] = overall
        return {
            "data": self.data,
            "confidence": confidence,
            "evidence": self.evidence,
            "line_item_confidence": self.line_item_confidence,
            "warnings": list(self.warnings),
        }


def _flat_header(row: list[Any]) -> tuple[dict[str, int], dict[str, int]] | None:
    canonical_cols: dict[str, int] = {}
    line_cols: dict[str, int] = {}
    label_cells = 0
    non_empty = 0
    for col, cell in enumerate(row):
        if cell is None or (isinstance(cell, str) and not cell.strip()):
            continue
        non_empty += 1
        if isinstance(cell, str) and cell.strip().endswith(":"):
            return None  # "Label:" style cells belong to key/value rows, not flat headers
        canon, inline = _split_label_value(cell)
        if canon is not None:
            if inline is not None:
                return None  # inline value -> key/value row, not a header
            canonical_cols.setdefault(canon, col)
            label_cells += 1
            continue
        line_field = _line_item_field(cell)
        if line_field is not None:
            line_cols.setdefault(line_field, col)
            label_cells += 1
            continue
        if isinstance(cell, str):
            continue  # tolerate unknown text columns
        return None  # numeric cell in a header row -> not a header
    if (
        len(canonical_cols) >= 2
        and non_empty > 0
        and label_cells / non_empty >= 0.7
        and any(field in canonical_cols for field in ("invoice_number", "invoice_date",
                                                      "supplier_name", "total"))
    ):
        return canonical_cols, line_cols
    return None


def _parse_flat_sheet(
    sheet: Sheet, settings: Settings, header_idx: int | None = None
) -> list[_RecordBuilder]:
    rows = sheet.rows
    canonical_cols: dict[str, int] = {}
    line_cols: dict[str, int] = {}
    if header_idx is None:
        for idx, row in enumerate(rows):
            header = _flat_header(row)
            if header is not None:
                header_idx = idx
                break
    if header_idx is None:
        return []
    header = _flat_header(rows[header_idx])
    if header is None:
        return []
    canonical_cols, line_cols = header

    records: list[_RecordBuilder] = []
    desc_col = line_cols.get("description")
    for r in range(header_idx + 1, len(rows)):
        row = rows[r]
        if _is_empty_row(row):
            continue
        if _flat_header(row) is not None:
            continue  # repeated header
        record = _RecordBuilder()
        for field, col in canonical_cols.items():
            raw = row[col] if col < len(row) else None
            if raw is None or (isinstance(raw, str) and not raw.strip()):
                continue
            record.set_parsed(field, raw, sheet.name, _cell_ref(r, col), confidence=0.95)
        if desc_col is not None:
            raw_desc = row[desc_col] if desc_col < len(row) else None
            desc = _parse_text(raw_desc)
            if desc and _canonical_label(desc) not in _SUMMARY_LABELS:
                item: dict[str, Any] = {"description": desc}
                ev: dict[str, str] = {"description": _cell_ref(r, desc_col)}
                conf: dict[str, float] = {"description": 0.9}
                for field in ("quantity", "unit_price", "amount", "tax_rate"):
                    li_col = line_cols.get(field)
                    if li_col is None:
                        continue
                    raw = row[li_col] if li_col < len(row) else None
                    if raw is None or (isinstance(raw, str) and not raw.strip()):
                        continue
                    if field == "quantity":
                        value = _parse_qty(raw)
                    elif field == "tax_rate":
                        value = _parse_rate(raw)
                    else:
                        value = _parse_amount(raw)
                    if value is not None:
                        item[field] = value
                        ev[field] = _cell_ref(r, li_col)
                        conf[field] = 0.9
                if any(item.get(k) is not None for k in ("quantity", "unit_price", "amount")):
                    record.add_line_item(item, sheet.name, ev, conf)
        if record.has_any_value():
            record.warnings.extend(sheet.warnings)
            records.append(record)
            if len(records) > settings.max_records_per_document:
                raise PipelineError(
                    "SHEET_LIMIT",
                    f"Spreadsheet exceeds {settings.max_records_per_document} invoice records",
                )
    return records


def _line_item_header(row: list[Any]) -> dict[str, int] | None:
    cols: dict[str, int] = {}
    for col, cell in enumerate(row):
        field = _line_item_field(cell)
        if field is not None:
            cols.setdefault(field, col)
    if len(cols) >= 2 and ("description" in cols or ("quantity" in cols and "amount" in cols)):
        return cols
    return None


def _parse_line_item_row(
    row: list[Any], row_idx: int, cols: dict[str, int]
) -> tuple[dict[str, Any] | None, dict[str, str], dict[str, float]]:
    def get(col: int) -> Any:
        return row[col] if col < len(row) else None

    desc_col = cols.get("description")
    desc = _parse_text(get(desc_col)) if desc_col is not None else None
    if not desc:
        return None, {}, {}
    if _canonical_label(desc) in _SUMMARY_LABELS:
        return None, {}, {}

    item: dict[str, Any] = {"description": desc}
    evidence_cells: dict[str, str] = {}
    confidence: dict[str, float] = {"description": 0.9}
    if desc_col is not None:
        evidence_cells["description"] = _cell_ref(row_idx, desc_col)
    for field in ("quantity", "unit_price", "amount", "tax_rate"):
        col = cols.get(field)
        if col is None:
            continue
        raw = get(col)
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            continue
        if field == "quantity":
            value = _parse_qty(raw)
        elif field == "tax_rate":
            value = _parse_rate(raw)
        else:
            value = _parse_amount(raw)
        if value is not None:
            item[field] = value
            evidence_cells[field] = _cell_ref(row_idx, col)
            confidence[field] = 0.9
    if not any(item.get(k) is not None for k in ("quantity", "unit_price", "amount")):
        return None, {}, {}
    return item, evidence_cells, confidence


def _scan_kv_row(record: _RecordBuilder, row: list[Any], row_idx: int, sheet_name: str) -> None:
    col = 0
    while col < len(row):
        canon, inline = _split_label_value(row[col])
        if canon is None:
            col += 1
            continue
        if inline is not None:
            record.set_parsed(canon, inline, sheet_name, _cell_ref(row_idx, col))
            col += 1
            continue
        # Pure label: take the next non-empty cell to the right unless it is another label.
        probe = col + 1
        while probe < len(row):
            nxt = row[probe]
            if nxt is None or (isinstance(nxt, str) and not nxt.strip()):
                probe += 1
                continue
            next_canon, _ = _split_label_value(nxt)
            if next_canon is not None:
                break
            record.set_parsed(canon, nxt, sheet_name, _cell_ref(row_idx, probe))
            col = probe
            break
        col += 1


def _parse_kv_sheet(sheet: Sheet) -> _RecordBuilder | None:
    rows = sheet.rows
    table_header_idx: int | None = None
    line_cols: dict[str, int] = {}
    for idx, row in enumerate(rows):
        header = _line_item_header(row)
        if header is not None:
            table_header_idx = idx
            line_cols = header
            break

    items: list[tuple[dict[str, Any], dict[str, str], dict[str, float]]] = []
    table_end: int | None = None
    if table_header_idx is not None:
        r = table_header_idx + 1
        started = False
        while r < len(rows):
            row = rows[r]
            if _is_empty_row(row):
                if started:
                    break
                r += 1
                continue
            first_text = next(
                (str(cell).strip() for cell in row if cell is not None and str(cell).strip()), ""
            )
            if _canonical_label(first_text) in _SUMMARY_LABELS:
                break
            if _line_item_header(row) is not None:
                r += 1
                continue
            item, evidence_cells, confidence = _parse_line_item_row(row, r, line_cols)
            if item is not None:
                items.append((item, evidence_cells, confidence))
                started = True
            r += 1
        table_end = r

    record = _RecordBuilder()
    skip_rows: set[int] = set()
    for r, row in enumerate(rows):
        if (
            table_header_idx is not None
            and table_end is not None
            and table_header_idx <= r < table_end
        ):
            continue
        if r in skip_rows:
            continue
        if _pair_label_row_with_values(record, rows, r, skip_rows, sheet.name):
            continue
        _scan_kv_row(record, row, r, sheet.name)
    for item, evidence_cells, confidence in items:
        record.add_line_item(item, sheet.name, evidence_cells, confidence)
    if not record.has_any_value():
        return None
    record.warnings.extend(sheet.warnings)
    return record


def _kv_pair_in_row(row: list[Any]) -> bool:
    """True when the row contains at least one canonical label paired with a value."""
    if _flat_header(row) is not None:
        return False
    for col, cell in enumerate(row):
        canon, inline = _split_label_value(cell)
        if canon is None:
            continue
        if inline is not None:
            return True
        probe = col + 1
        while probe < len(row):
            nxt = row[probe]
            if nxt is None or (isinstance(nxt, str) and not nxt.strip()):
                probe += 1
                continue
            next_canon, _ = _split_label_value(nxt)
            if next_canon is None:
                return True
            break
    return False


def _detect_sheet_layout(rows: list[list[Any]]) -> tuple[str, int] | None:
    """Find the earliest layout anchor: flat header, line-item header or key/value row.

    Deciding by anchor order prevents a horizontal summary label row near the bottom of a
    key/value sheet from being mistaken for a flat-table header.
    """
    for idx, row in enumerate(rows):
        if _flat_header(row) is not None:
            return ("flat", idx)
        if _line_item_header(row) is not None:
            return ("kv", idx)
        if _kv_pair_in_row(row):
            return ("kv", idx)
    return None


def _pair_label_row_with_values(
    record: _RecordBuilder,
    rows: list[list[Any]],
    r: int,
    skip_rows: set[int],
    sheet_name: str,
) -> bool:
    """Pair a label-only row (e.g. ``Subtotal: | Tax: | Total:``) with the numeric row below."""
    row = rows[r]
    labels: list[tuple[int, str]] = []
    has_inline = False
    for col, cell in enumerate(row):
        canon, inline = _split_label_value(cell)
        if canon is None:
            continue
        if inline is not None:
            has_inline = True
            break
        labels.append((col, canon))
    if has_inline or len(labels) < 2 or r + 1 >= len(rows):
        return False
    next_row = rows[r + 1]
    if _is_empty_row(next_row):
        return False
    paired: list[tuple[str, int, Any]] = []
    for col, canon in labels:
        value_col: int | None = None
        if col < len(next_row) and next_row[col] is not None:
            value_col = col
        elif col + 1 < len(next_row) and next_row[col + 1] is not None:
            value_col = col + 1
        if value_col is None:
            continue
        raw = next_row[value_col]
        if _FIELD_PARSERS[canon](raw) is None:
            continue
        paired.append((canon, value_col, raw))
    if len(paired) < 2:
        return False
    for canon, value_col, raw in paired:
        record.set_parsed(canon, raw, sheet_name, _cell_ref(r + 1, value_col))
    skip_rows.add(r + 1)
    return True


def extract_tabular(content: DocumentContent, settings: Settings) -> list[dict[str, Any]]:
    """Extract canonical invoice envelope(s) from parsed sheets (flat or key/value+table)."""
    records: list[_RecordBuilder] = []
    for sheet in content.sheets:
        layout = _detect_sheet_layout(sheet.rows)
        if layout is not None and layout[0] == "flat":
            flat_records = _parse_flat_sheet(sheet, settings, header_idx=layout[1])
            if flat_records:
                records.extend(flat_records)
                continue
        kv_record = _parse_kv_sheet(sheet)
        if kv_record is not None:
            records.append(kv_record)
    if len(records) > settings.max_records_per_document:
        raise PipelineError(
            "SHEET_LIMIT",
            f"Spreadsheet exceeds {settings.max_records_per_document} invoice records",
        )
    if not records:
        empty = _RecordBuilder()
        empty.warnings.extend(content.warnings)
        return [empty.envelope()]
    return [record.envelope() for record in records]

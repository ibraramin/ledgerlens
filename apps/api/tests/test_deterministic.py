from __future__ import annotations

from decimal import Decimal

from conftest import FIXTURE_PDF

from ledgerlens.pipeline.deterministic import (
    _detect_currency,
    extract_invoice_deterministic,
    extract_invoice_v0,
    parse_date,
    words_to_number,
)
from ledgerlens.pipeline.text import PageContent, PdfContent, extract_pdf_pages


def _content(text: str) -> PdfContent:
    return PdfContent(
        page_count=1,
        pages=[PageContent(page_no=1, width=612.0, height=792.0, text=text)],
    )


def test_parse_date_formats() -> None:
    assert parse_date("2026-01-15") == "2026-01-15"
    assert parse_date("01/15/2026") == "2026-01-15"
    assert parse_date("January 15, 2026") == "2026-01-15"
    assert parse_date("15 Jan 2026") == "2026-01-15"
    assert parse_date("15 January 2026") == "2026-01-15"
    assert parse_date("not a date") is None


def test_extract_invoice_from_fixture() -> None:
    content = extract_pdf_pages(FIXTURE_PDF)
    extracted = extract_invoice_v0(content)
    data = extracted["data"]
    assert data["invoice_number"] == "INV-2026-0042"
    assert data["invoice_date"] == "2026-01-15"
    assert data["supplier_name"] == "ACME SUPPLIES LTD"
    assert data["customer_name"] == "Globex Corporation"
    assert data["currency"] == "USD"
    assert data["subtotal"] == 1200.0
    assert data["tax"] == 120.0
    assert data["total"] == 1320.0
    assert data["due_date"] is None
    items = data["line_items"]
    assert len(items) == 2
    assert items[0] == {
        "line_no": 1,
        "description": "Widget A",
        "quantity": 10.0,
        "unit_price": 100.0,
        "tax_rate": None,
        "amount": 1000.0,
    }
    assert items[1]["description"] == "Widget B"
    assert items[1]["quantity"] == 5.0
    assert items[1]["unit_price"] == 40.0
    assert items[1]["amount"] == 200.0

    confidence = extracted["confidence"]
    assert confidence["invoice_number"] == 0.9
    assert confidence["supplier_name"] == 0.9
    assert 0 < confidence["overall"] <= 1

    evidence = extracted["evidence"]
    assert evidence["invoice_number"][0]["page"] == 1
    assert len(evidence["invoice_number"][0]["bbox"]) == 4
    assert "INV-2026-0042" in evidence["invoice_number"][0]["snippet"]
    assert evidence["currency"], "currency evidence must resolve from the text"
    assert "total" in evidence
    assert len(extracted["line_item_confidence"]) == 2


def test_labeled_day_first_date_and_underscore_invoice_number() -> None:
    text = "INVOICE\nInvoice No: INV_2026_001\nInvoice Date: 15 January 2026\nTotal Due: 10.00\n"
    extracted = extract_invoice_v0(_content(text))
    data = extracted["data"]
    assert data["invoice_number"] == "INV_2026_001"
    assert data["invoice_date"] == "2026-01-15"
    assert data["total"] == 10.0
    # No supplier label in this document -> must stay null (never invented).
    assert data["supplier_name"] is None
    assert extracted["confidence"]["supplier_name"] == 0.0


def test_missing_fields_stay_null() -> None:
    extracted = extract_invoice_v0(_content("Delivery note\nnothing to see here\nDate: 2026-01-15"))
    data = extracted["data"]
    assert data["invoice_number"] is None
    assert data["invoice_date"] is None  # unlabeled dates are never guessed
    assert data["supplier_name"] is None  # unlabeled first lines are never guessed
    assert data["customer_name"] is None
    assert data["currency"] is None
    assert data["subtotal"] is None
    assert data["tax"] is None
    assert data["total"] is None
    assert data["line_items"] == []
    assert extracted["confidence"]["invoice_number"] == 0.0
    assert extracted["confidence"]["invoice_date"] == 0.0
    assert extracted["confidence"]["overall"] == 0.0


# ---------------------------------------------------------------------------
# Plan-3 deterministic v1 upgrades
# ---------------------------------------------------------------------------


def test_label_variants_and_due_date() -> None:
    text = (
        "INVOICE\nBill No: BL-2026-7\nBill Date: 2 March 2026\n"
        "Payment Due: 2026-03-31\nTotal Due: 10.00\n"
    )
    data = extract_invoice_deterministic(_content(text))["data"]
    assert data["invoice_number"] == "BL-2026-7"
    assert data["invoice_date"] == "2026-03-02"
    assert data["due_date"] == "2026-03-31"

    receipt = extract_invoice_deterministic(
        _content("Receipt No: RCP-001\nIssue Date: 15 Jan 2026\nTotal 5.00\n")
    )["data"]
    assert receipt["invoice_number"] == "RCP-001"
    assert receipt["invoice_date"] == "2026-01-15"


def test_section_address_and_tax_id() -> None:
    text = (
        "INVOICE\n"
        "Invoice No: INV-1\n"
        "Bill From: Acme Supplies Ltd\n"
        "123 Market Street\n"
        "VAT No: GB123456789\n"
        "Bill To: Globex Corporation\n"
        "500 Elm Avenue, Springfield\n"
        "Total 10.00\n"
    )
    extracted = extract_invoice_deterministic(_content(text))
    data = extracted["data"]
    assert data["supplier_name"] == "Acme Supplies Ltd"
    assert data["supplier_address"] == "123 Market Street"
    assert data["supplier_tax_id"] == "GB123456789"
    assert data["customer_name"] == "Globex Corporation"
    assert data["customer_address"] == "500 Elm Avenue, Springfield"
    assert extracted["confidence"]["supplier_address"] == 0.65
    assert extracted["confidence"]["supplier_tax_id"] == 0.85
    # Plain text without blocks has no resolvable bbox evidence (keys omitted, never faked).
    assert "supplier_address" not in extracted["evidence"]
    assert "supplier_tax_id" not in extracted["evidence"]


def test_explicit_address_label_wins() -> None:
    text = (
        "Invoice No: INV-1\nBill From: Acme Ltd\nSupplier Address: 9 Road St, City\nTotal 10.00\n"
    )
    extracted = extract_invoice_deterministic(_content(text))
    assert extracted["data"]["supplier_address"] == "9 Road St, City"
    assert extracted["confidence"]["supplier_address"] == 0.88


def test_address_not_guessed_without_hint() -> None:
    text = "Invoice No: INV-1\nBill From: Acme Ltd\nThank you for your business\nTotal 10.00\n"
    data = extract_invoice_deterministic(_content(text))["data"]
    assert data["supplier_address"] is None


def test_at_sign_line_items_with_tax_rate() -> None:
    text = (
        "Invoice No: INV-1\n"
        "Invoice Date: 2026-01-15\n"
        "Bill From: Acme Ltd\n"
        "Widget A  10  @ 100.00  1000.00  10%\n"
        "Widget B  5  40.00  200.00\n"
        "Subtotal  1200.00\n"
        "Tax  120.00\n"
        "Total  1320.00\n"
    )
    extracted = extract_invoice_deterministic(_content(text))
    items = extracted["data"]["line_items"]
    assert len(items) == 2
    assert items[0]["description"] == "Widget A"
    assert items[0]["quantity"] == 10.0 and items[0]["unit_price"] == 100.0
    assert items[0]["amount"] == 1000.0 and items[0]["tax_rate"] == 10.0
    assert items[1]["tax_rate"] is None
    assert extracted["line_item_confidence"][0]["tax_rate"] == 0.85
    assert extracted["line_item_confidence"][1]["tax_rate"] == 0.0


def test_receipt_amount_only_rows_skip_totals() -> None:
    text = (
        "Receipt No: RCP-9\n"
        "Issue Date: 2026-01-15\n"
        "Coffee  4.50\n"
        "Sandwich  7.25\n"
        "Subtotal  11.75\n"
        "Tax  0.00\n"
        "Total  11.75\n"
        "Cash  20.00\n"
        "Change  8.25\n"
    )
    extracted = extract_invoice_deterministic(_content(text))
    items = extracted["data"]["line_items"]
    assert [(i["description"], i["amount"]) for i in items] == [("Coffee", 4.5), ("Sandwich", 7.25)]
    assert all(i["quantity"] is None and i["unit_price"] is None for i in items)
    assert extracted["line_item_confidence"][0]["amount"] == 0.8
    assert extracted["data"]["subtotal"] == 11.75
    assert extracted["data"]["tax"] == 0.0
    assert extracted["data"]["total"] == 11.75


def test_currency_variants() -> None:
    assert (
        extract_invoice_deterministic(_content("Total  £1,320.00\n"))["data"]["currency"] == "GBP"
    )
    assert extract_invoice_deterministic(_content("Total  €99.00\n"))["data"]["currency"] == "EUR"
    assert (
        extract_invoice_deterministic(_content("Currency: JPY\nTotal  ¥1,320.00\n"))["data"][
            "currency"
        ]
        == "JPY"
    )
    assert (
        extract_invoice_deterministic(_content("Invoice No: INV-1\nTotal  10.00\n"))["data"][
            "currency"
        ]
        is None
    )


def test_detect_currency_ignores_lowercase_english_words() -> None:
    # Common English words that collide with ISO codes (ALL/TRY/TOP/PEN) must not be
    # detected when written lowercase in free text.
    assert _detect_currency("we can try all top pen items") == (None, None)
    assert _detect_currency("Total TWD 100") == ("TWD", "TWD")
    assert _detect_currency("Currency: eur") == ("EUR", "Currency: eur")
    assert _detect_currency("Currency: USD") == ("USD", "Currency: USD")
    assert _detect_currency("Total $100") == ("USD", "$")


def test_more_date_formats_labeled() -> None:
    for raw, expected in [
        ("15.01.2026", "2026-01-15"),
        ("Jan 15, 2026", "2026-01-15"),
        ("15-Jan-2026", "2026-01-15"),
        ("2026/01/15", "2026-01-15"),
    ]:
        data = extract_invoice_deterministic(_content(f"Invoice Date: {raw}\n"))["data"]
        assert data["invoice_date"] == expected, raw


def test_words_to_number_parser() -> None:
    assert words_to_number("One Thousand Three Hundred Twenty and 00/100") == 1320
    assert words_to_number("one hundred fifteen dollars and 50/100") == Decimal("115.50")
    assert words_to_number("Ninety-Nine and 99/100") == Decimal("99.99")
    assert words_to_number("two million fifty thousand") == 2050000
    assert words_to_number("no numbers here") is None
    assert words_to_number("") is None


def test_totals_in_words_match_boosts_and_mismatch_warns() -> None:
    base = "Invoice No: INV-1\nInvoice Date: 2026-01-15\nBill From: Acme Ltd\nTotal  1320.00\n"
    ok = extract_invoice_deterministic(
        _content(base + "Total in words: One thousand three hundred twenty and 00/100\n")
    )
    assert ok["confidence"]["total"] == 0.95
    assert ok["warnings"] == []

    bad = extract_invoice_deterministic(
        _content(base + "Total in words: One thousand five hundred and 00/100\n")
    )
    assert bad["confidence"]["total"] == 0.72
    assert any("totals_in_words_mismatch" in w for w in bad["warnings"])


def test_sub_total_spacing_never_hijacks_total() -> None:
    for label in ("Sub Total", "Sub  Total", "Sub-Total", "Subtotal"):
        text = f"{label}  1000.00\nTax  150.00\nTotal  1150.00\n"
        extracted = extract_invoice_deterministic(_content(text))
        data = extracted["data"]
        assert data["subtotal"] == 1000.0, label
        assert data["total"] == 1150.0, label


def test_words_with_cents_tens() -> None:
    assert words_to_number("One hundred dollars and fifty cents") == Decimal("100.50")
    assert words_to_number("one hundred dollars and 50 cents") == Decimal("100.50")
    assert words_to_number("One hundred dollars and 50/100") == Decimal("100.50")
    assert words_to_number("twelve dollars and 75 cents") == Decimal("12.75")
    assert words_to_number("one hundred dollars and twenty five cents") == Decimal("100.25")
    assert words_to_number("Ninety nine dollars and ninety nine cents") == Decimal("99.99")
    assert words_to_number("Five dollars and zero cents") == Decimal("5.00")
    assert words_to_number("one hundred and 25/100") == Decimal("100.25")
    # Cents clause matching a total line still cross-checks cleanly.
    text = (
        "Invoice No: INV-1\nInvoice Date: 2026-01-15\nBill From: Acme Ltd\n"
        "Total  100.50\nTotal in words: One hundred dollars and fifty cents\n"
    )
    extracted = extract_invoice_deterministic(_content(text))
    assert extracted["confidence"]["total"] == 0.95
    assert extracted["warnings"] == []


def test_line_items_keep_source_order_when_mixed() -> None:
    text = (
        "Receipt No: RCP-3\n"
        "Widget A  2  5.00  10.00\n"
        "Coffee  4.50\n"
        "Widget B  1  7.00  7.00\n"
        "Tea  3.25\n"
        "Subtotal  24.75\n"
        "Total  24.75\n"
    )
    items = extract_invoice_deterministic(_content(text))["data"]["line_items"]
    assert [(i["line_no"], i["description"]) for i in items] == [
        (1, "Widget A"),
        (2, "Coffee"),
        (3, "Widget B"),
        (4, "Tea"),
    ]
    assert all(i["line_no"] == index for index, i in enumerate(items, start=1))


def test_unlabeled_first_line_and_date_are_never_guessed() -> None:
    text = "ACME SUPPLIES LTD\n123 Market Street\nDate: 2026-01-15\nFrom the desk of: John\n"
    extracted = extract_invoice_deterministic(_content(text))
    data = extracted["data"]
    assert data["supplier_name"] is None
    assert data["invoice_date"] is None
    assert data["supplier_address"] is None


def test_ocr_block_evidence_and_line_item_cap() -> None:
    from ledgerlens.pipeline.content import Block, DocumentContent, PageContent

    page = PageContent(
        page_no=1,
        width=1000.0,
        height=1400.0,
        source="ocr",
        text=(
            "Invoice No: INV-77\n"
            "Invoice Date: 2026-01-15\n"
            "Bill From: Acme Ltd\n"
            "Widget A  10  100.00  1000.00\n"
            "Total  $1320.00"
        ),
        mean_conf=0.92,
        blocks=[
            Block(text="Invoice No: INV-77", bbox=[0.1, 0.05, 0.5, 0.09], conf=0.95),
            Block(text="Total  $1320.00", bbox=[0.1, 0.4, 0.5, 0.44], conf=0.93),
        ],
    )
    content = DocumentContent(page_count=1, pages=[page], kind="image", ocr_used=True, ocr_pages=1)
    extracted = extract_invoice_deterministic(content)
    assert extracted["data"]["total"] == 1320.0
    assert extracted["data"]["currency"] == "USD"
    assert extracted["evidence"]["invoice_number"][0]["source"] == "ocr"
    assert extracted["evidence"]["invoice_number"][0]["bbox"] == [0.1, 0.05, 0.5, 0.09]
    # A line item whose value has no matching block gets no evidence entry (never invented).
    assert extracted["data"]["line_items"][0]["amount"] == 1000.0
    assert "line_items.0.amount" not in extracted["evidence"]

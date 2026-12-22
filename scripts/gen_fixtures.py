#!/usr/bin/env python
"""Generate the committed Plan 1 fixture PDF (a clean, single-page digital invoice)."""

from __future__ import annotations

from pathlib import Path

from reportlab.lib.pagesizes import LETTER
from reportlab.pdfgen import canvas

REPO_ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = REPO_ROOT / "apps" / "api" / "tests" / "fixtures"


def build_sample_invoice(path: Path) -> None:
    width, height = LETTER
    c = canvas.Canvas(str(path), pagesize=LETTER)
    y = height - 60

    c.setFont("Helvetica-Bold", 16)
    c.drawString(50, y, "ACME SUPPLIES LTD")
    y -= 18
    c.setFont("Helvetica", 10)
    c.drawString(50, y, "123 Market Street, Springfield")
    y -= 40

    c.setFont("Helvetica-Bold", 20)
    c.drawString(50, y, "INVOICE")
    y -= 26
    c.setFont("Helvetica", 10)
    c.drawString(50, y, "Invoice No: INV-2026-0042")
    y -= 14
    c.drawString(50, y, "Invoice Date: 2026-01-15")
    y -= 14
    c.drawString(50, y, "Bill To: Globex Corporation")
    y -= 30

    cols = [50, 370, 450, 540]
    c.setFont("Helvetica-Bold", 10)
    c.drawString(cols[0], y, "Description")
    c.drawString(cols[1], y, "Qty")
    c.drawString(cols[2], y, "Unit Price")
    c.drawString(cols[3], y, "Amount")
    y -= 6
    c.line(50, y, 585, y)
    y -= 18

    c.setFont("Helvetica", 10)
    rows = [
        ("Widget A", "10", "$100.00", "$1,000.00"),
        ("Widget B", "5", "$40.00", "$200.00"),
    ]
    for desc, qty, unit, amount in rows:
        c.drawString(cols[0], y, desc)
        c.drawString(cols[1], y, qty)
        c.drawString(cols[2], y, unit)
        c.drawString(cols[3], y, amount)
        y -= 16

    y -= 8
    c.line(50, y, 585, y)
    y -= 20

    c.setFont("Helvetica", 10)
    for label, amount in (("Subtotal:", "$1,200.00"), ("Tax (10%):", "$120.00")):
        c.drawString(380, y, label)
        c.drawString(480, y, amount)
        y -= 14

    c.setFont("Helvetica-Bold", 11)
    c.drawString(380, y, "Total Due:")
    c.drawString(480, y, "$1,320.00")
    y -= 16
    c.setFont("Helvetica", 10)
    c.drawString(380, y, "Currency: USD")

    c.showPage()
    c.save()


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    target = OUT_DIR / "sample_invoice.pdf"
    build_sample_invoice(target)
    print(f"wrote {target} ({target.stat().st_size} bytes)")


if __name__ == "__main__":
    main()

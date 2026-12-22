#!/usr/bin/env python
"""Generate the committed test fixtures (Plan 2 format matrix + hostile corpus).

Run from ``apps/api`` with ``uv run python ../../scripts/gen_fixtures.py``.

Format matrix (apps/api/tests/fixtures/):
- sample_invoice.pdf / incomplete_slip.pdf (Plan 1 digital PDFs)
- multi_page.pdf (2-page digital PDF)
- scanned_invoice.pdf (image-only PDF), scanned_invoice.png, scanned_invoice.jpg
- multi_page_scanned.tiff (2 frames), exif_rotated.jpg (orientation tag 6)
- invoice_two_sheet.xlsx (key/value + line-item table sheet + Notes sheet + merged note)
- invoice_table.xls (XLS key/value + line-item table)
- flat_invoices.csv (3 invoice rows), invoice_kv_table.csv (semicolon key/value + table)

Hostile corpus (apps/api/tests/fixtures/hostile/):
- truncated.pdf, encrypted.pdf, corrupt.xlsx, corrupt.xls, corrupt.png, image_bomb.png,
  zip_bomb.xlsx, too_many_pages.pdf, blank.xlsx, bad_encoding.csv, blank.png
"""

from __future__ import annotations

import io
import struct
import zipfile
import zlib
from pathlib import Path

import numpy as np
import openpyxl
import pymupdf
import xlwt
from PIL import Image, ImageFilter, ImageFont
from reportlab.lib.pagesizes import LETTER
from reportlab.pdfgen import canvas

REPO_ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = REPO_ROOT / "apps" / "api" / "tests" / "fixtures"
HOSTILE_DIR = OUT_DIR / "hostile"


# --------------------------------------------------------------------------- digital PDFs


def _draw_invoice(c: canvas.Canvas) -> None:
    _width, height = LETTER
    y = height - 60

    c.setFont("Helvetica-Bold", 20)
    c.drawString(50, y, "INVOICE")
    y -= 26

    c.setFont("Helvetica", 10)
    c.drawString(50, y, "Invoice No: INV-2026-0042")
    y -= 14
    c.drawString(50, y, "Invoice Date: 2026-01-15")
    y -= 14
    c.drawString(50, y, "Bill From: ACME SUPPLIES LTD")
    y -= 14
    c.drawString(50, y, "123 Market Street, Springfield")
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


def build_sample_invoice(path: Path) -> None:
    c = canvas.Canvas(str(path), pagesize=LETTER)
    _draw_invoice(c)
    c.showPage()
    c.save()


def build_incomplete_slip(path: Path) -> None:
    _width, height = LETTER
    c = canvas.Canvas(str(path), pagesize=LETTER)
    y = height - 72
    c.setFont("Helvetica-Bold", 16)
    c.drawString(72, y, "DELIVERY CONFIRMATION SLIP")
    y -= 24
    c.setFont("Helvetica", 11)
    for line in (
        "Thank you for your order.",
        "Package: 1 of 2",
        "Carrier: SwiftPost",
        "No invoice details are printed on this slip.",
    ):
        c.drawString(72, y, line)
        y -= 16
    c.showPage()
    c.save()


def build_multi_page_pdf(path: Path, sample_pdf: Path) -> None:
    doc = pymupdf.open()
    with pymupdf.open(str(sample_pdf)) as source:
        doc.insert_pdf(source)
    page = doc.new_page(width=612, height=792)
    page.insert_text((72, 90), "Payment Terms", fontsize=16)
    terms = [
        "Payment is due within 30 days of receipt.",
        "Late payments may incur a monthly service charge of 2%.",
        "Please quote your account reference with every remittance.",
        "Questions? Contact our billing department.",
    ]
    for index, line in enumerate(terms):
        page.insert_text((72, 130 + index * 20), line, fontsize=11)
    doc.save(str(path), deflate=True)
    doc.close()


# --------------------------------------------------------------------------- image fixtures


def _render_pdf_image(pdf_path: Path, dpi: int = 150) -> Image.Image:
    with pymupdf.open(str(pdf_path)) as doc:
        page = doc.load_page(0)
        pixmap = page.get_pixmap(dpi=dpi, alpha=False)
        return Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)


def _degrade(image: Image.Image, *, angle: float = 2.0, noise: float = 3.0) -> Image.Image:
    rotated = image.rotate(angle, resample=Image.BICUBIC, expand=False, fillcolor=(255, 255, 255))
    blurred = rotated.filter(ImageFilter.GaussianBlur(radius=0.4))
    array = np.asarray(blurred, dtype=np.float32)
    rng = np.random.default_rng(42)
    noisy = np.clip(array + rng.normal(0.0, noise, array.shape), 0, 255).astype(np.uint8)
    return Image.fromarray(noisy, mode="RGB")


def _text_page_image(
    title: str, lines: list[str], width: int = 1275, height: int = 1650
) -> Image.Image:
    page = Image.new("RGB", (width, height), (255, 255, 255))
    from PIL import ImageDraw

    draw = ImageDraw.Draw(page)
    try:
        title_font = ImageFont.load_default(size=44)
        body_font = ImageFont.load_default(size=30)
    except TypeError:  # pragma: no cover - very old Pillow
        title_font = ImageFont.load_default()
        body_font = ImageFont.load_default()
    draw.text((90, 110), title, fill=(0, 0, 0), font=title_font)
    for index, line in enumerate(lines):
        draw.text((90, 210 + index * 60), line, fill=(0, 0, 0), font=body_font)
    return page


def _image_to_pdf(jpeg_bytes: bytes, path: Path) -> None:
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    page.insert_image(pymupdf.Rect(0, 0, 612, 792), stream=jpeg_bytes)
    doc.save(str(path), deflate=True)
    doc.close()


def build_image_fixtures(sample_pdf: Path) -> None:
    clean = _render_pdf_image(sample_pdf, dpi=150)
    degraded = _degrade(clean).convert("L")
    degraded.save(OUT_DIR / "scanned_invoice.png", format="PNG")
    jpeg_buffer = io.BytesIO()
    degraded.save(jpeg_buffer, format="JPEG", quality=78)
    (OUT_DIR / "scanned_invoice.jpg").write_bytes(jpeg_buffer.getvalue())
    _image_to_pdf(jpeg_buffer.getvalue(), OUT_DIR / "scanned_invoice.pdf")

    page2 = _text_page_image("PAYMENT TERMS", ["Net 30 days from receipt.", "Thank you."])
    degraded.save(
        OUT_DIR / "multi_page_scanned.tiff",
        format="TIFF",
        save_all=True,
        append_images=[page2.convert("L")],
        compression="tiff_deflate",
    )

    # EXIF orientation 6: pixels are stored rotated 90° CCW; viewers rotate 90° CW.
    rotated = clean.convert("L").rotate(90, expand=True)
    exif = Image.Exif()
    exif[274] = 6
    rotated.save(OUT_DIR / "exif_rotated.jpg", format="JPEG", quality=80, exif=exif)

    white = Image.new("L", (900, 1200), 255)
    white.save(HOSTILE_DIR / "blank.png", format="PNG")


# --------------------------------------------------------------------------- spreadsheets


def build_two_sheet_xlsx(path: Path) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Invoice"
    rows: list[list[object]] = [
        ["Invoice No:", "INV-XLSX-0001", "Invoice Date:", "2026-02-03"],
        ["Supplier:", "Northwind Traders Ltd", None, None],
        ["Customer:", "Contoso Corp", "Currency:", "USD"],
        [],
        ["Description", "Qty", "Unit Price", "Amount"],
        ["Consulting Hours", 10, 150.0, 1500.0],
        ["Travel", 2, 50.0, 100.0],
        [],
        ["Subtotal:", None, None, 1600.0],
        ["Tax (10%):", None, None, 160.0],
        ["Total Due:", None, None, 1760.0],
        [],
        ["Payment terms: Net 30", None, None],
    ]
    for row in rows:
        ws.append(row)
    ws.merge_cells("A13:C13")
    notes = wb.create_sheet("Notes")
    notes.append(["Exported from the ERP system."])
    notes.append(["Internal copy."])
    wb.save(path)


def build_xls(path: Path) -> None:
    wb = xlwt.Workbook(encoding="utf-8")
    ws = wb.add_sheet("Invoice")
    rows: list[list[object]] = [
        ["Invoice No:", "INV-XLS-0002", "Invoice Date:", "2026-02-05"],
        ["Supplier:", "Legacy Supplies Inc", None, None],
        ["Customer:", "Old Town LLC", "Currency:", "USD"],
        [],
        ["Description", "Qty", "Unit Price", "Amount"],
        ["Hardware Kit", 4, 25.0, 100.0],
        ["Installation", 1, 50.0, 50.0],
        [],
        ["Subtotal:", None, None, 150.0],
        ["Tax (10%):", None, None, 15.0],
        ["Total Due:", None, None, 165.0],
    ]
    for r, row in enumerate(rows):
        for c, value in enumerate(row):
            if value is not None:
                ws.write(r, c, value)
    wb.save(str(path))


def build_flat_csv(path: Path) -> None:
    lines = [
        "Invoice Number,Invoice Date,Supplier Name,Customer Name,Currency,Subtotal,Tax,Total",
        "INV-CSV-1001,2026-03-01,Alpha Parts Ltd,Beta Corp,USD,100.00,10.00,110.00",
        "INV-CSV-1002,2026-03-02,Alpha Parts Ltd,Gamma Inc,USD,200.00,20.00,220.00",
        "INV-CSV-1003,2026-03-03,Delta Supplies,Gamma Inc,EUR,300.00,30.00,330.00",
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def build_kv_table_csv(path: Path) -> None:
    lines = [
        "Invoice No;INV-CSV-2001",
        "Invoice Date;2026-03-04",
        "Supplier;Harbor Trading Co",
        "Customer;Lakeside LLC",
        ";",
        "Description;Qty;Unit Price;Amount",
        "Item One;3;20.00;60.00",
        "Item Two;1;40.00;40.00",
        ";",
        "Subtotal;;;100.00",
        "Tax;;;10.00",
        "Total Due;;;110.00",
        "Currency;USD",
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


# --------------------------------------------------------------------------- hostile corpus


def _png_chunk(kind: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + kind
        + data
        + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    )


def build_image_bomb_png(path: Path) -> None:
    ihdr = struct.pack(">IIBBBBB", 30000, 30000, 8, 2, 0, 0, 0)
    payload = (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", zlib.compress(b"\x00"))
        + _png_chunk(b"IEND", b"")
    )
    path.write_bytes(payload)


def build_zip_bomb_xlsx(path: Path) -> None:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("xl/workbook.xml", "<workbook/>")
        with zf.open("xl/worksheets/sheet1.xml", "w") as handle:
            chunk = b" " * (1024 * 1024)
            for _ in range(120):  # 120 MB uncompressed, tiny compressed
                handle.write(chunk)


def build_hostile(sample_pdf: Path, encrypted_source: Path | None = None) -> None:
    raw = sample_pdf.read_bytes()
    (HOSTILE_DIR / "truncated.pdf").write_bytes(raw[: int(len(raw) * 0.35)])

    source = encrypted_source or sample_pdf
    doc = pymupdf.open(str(source))
    doc.save(
        str(HOSTILE_DIR / "encrypted.pdf"),
        encryption=pymupdf.PDF_ENCRYPT_AES_256,
        user_pw="secret",
        owner_pw="secret",
    )
    doc.close()

    (HOSTILE_DIR / "corrupt.xlsx").write_bytes(b"PK\x03\x04" + b"not a real zip archive" * 20)
    (HOSTILE_DIR / "corrupt.xls").write_bytes(
        b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64 + b"garbage" * 16
    )
    (HOSTILE_DIR / "corrupt.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"broken png bytes" * 8)
    (HOSTILE_DIR / "bad_encoding.csv").write_bytes(bytes(range(256)) * 4)

    wb = openpyxl.Workbook()
    wb.save(HOSTILE_DIR / "blank.xlsx")

    build_image_bomb_png(HOSTILE_DIR / "image_bomb.png")
    build_zip_bomb_xlsx(HOSTILE_DIR / "zip_bomb.xlsx")

    many = pymupdf.open()
    for _ in range(1001):
        many.new_page(width=612, height=792)
    many.save(str(HOSTILE_DIR / "too_many_pages.pdf"), deflate=True)
    many.close()


# --------------------------------------------------------------------------- main


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    HOSTILE_DIR.mkdir(parents=True, exist_ok=True)
    sample_pdf = OUT_DIR / "sample_invoice.pdf"
    builders = [
        ("sample_invoice.pdf", lambda p: build_sample_invoice(p)),
        ("incomplete_slip.pdf", lambda p: build_incomplete_slip(p)),
    ]
    for name, builder in builders:
        target = OUT_DIR / name
        builder(target)
        print(f"wrote {target.relative_to(REPO_ROOT)} ({target.stat().st_size} bytes)")

    build_multi_page_pdf(OUT_DIR / "multi_page.pdf", sample_pdf)
    build_image_fixtures(sample_pdf)
    build_two_sheet_xlsx(OUT_DIR / "invoice_two_sheet.xlsx")
    build_xls(OUT_DIR / "invoice_table.xls")
    build_flat_csv(OUT_DIR / "flat_invoices.csv")
    build_kv_table_csv(OUT_DIR / "invoice_kv_table.csv")
    build_hostile(sample_pdf)

    total = 0
    for path in sorted(OUT_DIR.rglob("*")):
        if path.is_file():
            size = path.stat().st_size
            total += size
            suffixes = (".xlsx", ".xls", ".csv", ".tiff", ".jpg", ".png", ".pdf")
            if path.parent == HOSTILE_DIR or path.suffix in suffixes:
                print(f"wrote {path.relative_to(REPO_ROOT)} ({size} bytes)")
    print(f"fixtures total: {total} bytes")


if __name__ == "__main__":
    main()

from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Any, Dict, List, Optional

import cv2
import numpy as np
import openpyxl
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas


def create_digital_invoice_pdf(
    path: Path,
    invoice_number: Optional[str],
    invoice_date: Optional[str],
    supplier: Optional[str],
    customer: Optional[str],
    items: List[Dict[str, Any]],
    subtotal: Optional[float],
    tax: Optional[float],
    total: Optional[float],
    currency: str = "USD",
    extra_filler_pages: int = 0,
) -> Path:
    """Create a realistic digital PDF invoice using ReportLab."""
    c = canvas.Canvas(str(path), pagesize=letter)
    width, height = letter

    def draw_header(page_num: int):
        y = height - 50
        c.setFont("Helvetica-Bold", 16)
        c.drawString(50, y, "INVOICE")
        c.setFont("Helvetica", 10)
        c.drawRightString(width - 50, y, f"Page {page_num}")
        y -= 26

        if supplier:
            c.setFont("Helvetica-Bold", 11)
            c.drawString(50, y, f"Supplier: {supplier}")
            y -= 16
        if customer:
            c.setFont("Helvetica", 10)
            c.drawString(50, y, f"Bill To: {customer}")
            y -= 16
        if invoice_number:
            c.drawString(50, y, f"Invoice Number: {invoice_number}")
            y -= 16
        if invoice_date:
            c.drawString(50, y, f"Invoice Date: {invoice_date}")
            y -= 16
        c.drawString(50, y, f"Currency: {currency}")
        return y - 20

    y = draw_header(1)

    if items:
        c.setFont("Helvetica-Bold", 10)
        c.drawString(50, y, "Description")
        c.drawString(290, y, "Qty")
        c.drawString(360, y, "Unit Price")
        c.drawString(460, y, "Line Total")
        y -= 14
        c.line(50, y, width - 50, y)
        y -= 16
        c.setFont("Helvetica", 10)

        for idx, it in enumerate(items):
            if y < 120:
                c.showPage()
                y = height - 60
                c.setFont("Helvetica", 10)
            c.drawString(50, y, str(it["description"])[:40])
            c.drawString(290, y, str(it["quantity"]))
            c.drawString(360, y, f"{it['unit_price']:.2f}")
            c.drawString(460, y, f"{it['line_total']:.2f}")
            y -= 16

    for p_idx in range(extra_filler_pages):
        c.showPage()
        c.setFont("Helvetica", 9)
        c.drawString(50, height - 50, f"Invoice Number: {invoice_number or 'N/A'} - Continuation Appendix Page {p_idx + 2}")
        c.drawString(50, height - 70, f"Supplier: {supplier or 'N/A'}")
        c.drawString(50, height - 90, "Supporting itemized usage log and transaction audit reference.")

    if extra_filler_pages > 0:
        y = height - 140
    else:
        y -= 16

    c.setFont("Helvetica-Bold", 10)
    sym = "$" if currency == "USD" else f"{currency} "
    if subtotal is not None:
        c.drawString(340, y, f"Subtotal: {sym}{subtotal:,.2f}")
        y -= 16
    if tax is not None:
        c.drawString(340, y, f"Tax: {sym}{tax:,.2f}")
        y -= 16
    if total is not None:
        c.drawString(340, y, f"Total: {sym}{total:,.2f}")

    c.save()
    return path


def create_multi_invoice_pdf(path: Path, invoices: List[Dict[str, Any]]) -> Path:
    """Create a multi-page PDF containing multiple distinct invoices."""
    c = canvas.Canvas(str(path), pagesize=letter)
    _, height = letter
    for idx, inv in enumerate(invoices):
        y = height - 50
        c.setFont("Helvetica-Bold", 15)
        c.drawString(50, y, "TAX INVOICE")
        y -= 24
        c.setFont("Helvetica", 10)
        c.drawString(50, y, f"Supplier: {inv['supplier_name']}")
        y -= 16
        c.drawString(50, y, f"Bill To: {inv['customer_name']}")
        y -= 16
        c.drawString(50, y, f"Invoice Number: {inv['invoice_number']}")
        y -= 16
        c.drawString(50, y, f"Invoice Date: {inv['invoice_date']}")
        y -= 24
        for li in inv.get("line_items", []):
            c.drawString(50, y, f"{li['description']}   {li['quantity']}   {li['unit_price']:.2f}   {li['line_total']:.2f}")
            y -= 16
        y -= 10
        c.drawString(340, y, f"Subtotal: ${inv['subtotal']:.2f}")
        y -= 16
        c.drawString(340, y, f"Tax: ${inv['tax']:.2f}")
        y -= 16
        c.drawString(340, y, f"Total: ${inv['total']:.2f}")
        if idx < len(invoices) - 1:
            c.showPage()
    c.save()
    return path


def _load_font(size: int):
    for candidate in ("arial.ttf", "DejaVuSans.ttf", "consola.ttf"):
        try:
            return ImageFont.truetype(candidate, size)
        except OSError:
            continue
    return ImageFont.load_default()


def render_invoice_image(
    lines: List[str],
    width: int = 1200,
    height: int = 1500,
    degrade: bool = False,
    skew_deg: float = 0.0,
) -> Image.Image:
    """Render an invoice text layout to a crisp or degraded (noisy/skewed/low-contrast) PIL image."""
    bg = 232 if degrade else 255
    img = Image.new("RGB", (width, height), (bg, bg, bg))
    draw = ImageDraw.Draw(img)
    font_title = _load_font(34)
    font_body = _load_font(24)

    y = 60
    for idx, ln in enumerate(lines):
        fnt = font_title if idx == 0 else font_body
        color = (55, 55, 55) if degrade else (15, 15, 15)
        draw.text((60, y), ln, fill=color, font=fnt)
        y += 48 if idx == 0 else 38

    if degrade or abs(skew_deg) > 0.1:
        arr = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
        if abs(skew_deg) > 0.1:
            h, w = arr.shape[:2]
            mat = cv2.getRotationMatrix2D((w // 2, h // 2), skew_deg, 1.0)
            arr = cv2.warpAffine(arr, mat, (w, h), borderMode=cv2.BORDER_REPLICATE)
        if degrade:
            noise = np.random.default_rng(7).normal(0, 10, arr.shape).astype(np.int16)
            arr = np.clip(arr.astype(np.int16) + noise, 0, 255).astype(np.uint8)
            arr = cv2.GaussianBlur(arr, (3, 3), 0)
        img = Image.fromarray(cv2.cvtColor(arr, cv2.COLOR_BGR2RGB))

    return img


def create_invoice_image_file(
    path: Path,
    invoice_number: str,
    invoice_date: str,
    supplier: str,
    customer: str,
    items: List[Dict[str, Any]],
    subtotal: float,
    tax: float,
    total: float,
    currency: str = "USD",
    degrade: bool = False,
    skew_deg: float = 0.0,
) -> Path:
    sym = "$" if currency == "USD" else f"{currency} "
    lines = [
        "INVOICE",
        f"Supplier: {supplier}",
        f"Bill To: {customer}",
        f"Invoice Number: {invoice_number}",
        f"Invoice Date: {invoice_date}",
        f"Currency: {currency}",
        "------------------------------------------------------------",
        "Description          Qty    Unit Price    Line Total",
    ]
    for it in items:
        lines.append(
            f"{it['description']:<20}   {it['quantity']}   {it['unit_price']:.2f}   {it['line_total']:.2f}"
        )
    lines.extend([
        "------------------------------------------------------------",
        f"Subtotal: {sym}{subtotal:.2f}",
        f"Tax: {sym}{tax:.2f}",
        f"Total: {sym}{total:.2f}",
    ])
    img = render_invoice_image(lines, degrade=degrade, skew_deg=skew_deg)
    img.save(path)
    return path


def create_multipage_tiff(path: Path, pages_data: List[List[str]]) -> Path:
    imgs = [render_invoice_image(lines) for lines in pages_data]
    imgs[0].save(path, save_all=True, append_images=imgs[1:], compression="tiff_deflate")
    return path


def create_scanned_pdf(path: Path, lines: List[str], degrade: bool = False) -> Path:
    """Create a raster-only (image-based) PDF with zero extractable digital text."""
    img = render_invoice_image(lines, degrade=degrade)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)

    import pymupdf as fitz

    pdf = fitz.open()
    page = pdf.new_page(width=612, height=792)
    page.insert_image(page.rect, stream=buf.getvalue())
    pdf.save(str(path))
    pdf.close()
    return path


def create_multisheet_xlsx(path: Path, sheets: Dict[str, List[List[Any]]]) -> Path:
    wb = openpyxl.Workbook()
    first = True
    for name, rows in sheets.items():
        ws = wb.active if first else wb.create_sheet(title=name)
        ws.title = name
        first = False
        for r in rows:
            ws.append(r)
    wb.save(str(path))
    return path


def create_csv_file(
    path: Path,
    headers: List[str],
    rows: List[List[Any]],
    delimiter: str = ",",
    encoding: str = "utf-8",
) -> Path:
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=delimiter)
    writer.writerow(headers)
    writer.writerows(rows)
    path.write_bytes(buf.getvalue().encode(encoding))
    return path

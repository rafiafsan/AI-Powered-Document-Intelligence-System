from __future__ import annotations

import time
from pathlib import Path

import pytest

from app.services.document_processor import DocumentProcessingError, process_document_file
from tests.helpers_dataset import (
    create_csv_file,
    create_digital_invoice_pdf,
    create_invoice_image_file,
    create_multipage_tiff,
    create_multisheet_xlsx,
    create_scanned_pdf,
)


def test_digital_pdf_and_1000_page_scale(tmp_path: Path):
    # Create a 1000-page digital PDF (1 invoice page + 999 appendix pages)
    pdf_path = tmp_path / "large_1000_pages.pdf"
    create_digital_invoice_pdf(
        pdf_path,
        invoice_number="INV-1000P-01",
        invoice_date="2026-11-15",
        supplier="Enterprise Cloud Corp",
        customer="Global Retail Ltd",
        items=[{"description": "Enterprise Cluster", "quantity": 2, "unit_price": 500.0, "line_total": 1000.0}],
        subtotal=1000.0,
        tax=100.0,
        total=1100.0,
        extra_filler_pages=999,
    )
    t0 = time.perf_counter()
    processed = process_document_file(pdf_path, ".pdf")
    elapsed = time.perf_counter() - t0

    assert processed.page_count == 1000
    assert len(processed.pages) == 1000
    assert processed.pages[0].extraction_method == "digital_pdf"
    assert "INV-1000P-01" in processed.pages[0].raw_text
    assert elapsed < 15.0, f"1000-page digital PDF took too long: {elapsed:.2f}s"


def test_scanned_pdf_ocr_extraction(tmp_path: Path):
    scanned = tmp_path / "scanned_inv.pdf"
    create_scanned_pdf(
        scanned,
        [
            "INVOICE",
            "Supplier: Nordic Logistics GmbH",
            "Bill To: Meridian Imports",
            "Invoice Number: INV-SCAN-778",
            "Invoice Date: 2026-10-02",
            "Subtotal: $400.00",
            "Tax: $40.00",
            "Total: $440.00",
        ],
    )
    processed = process_document_file(scanned, ".pdf")
    assert processed.page_count == 1
    assert processed.pages[0].extraction_method == "ocr"
    assert "Nordic" in processed.pages[0].raw_text
    assert "778" in processed.pages[0].raw_text


def test_poor_quality_skewed_jpg_and_multipage_tiff_ocr(tmp_path: Path):
    degraded_jpg = tmp_path / "degraded.jpg"
    create_invoice_image_file(
        degraded_jpg,
        invoice_number="INV-IMG-901",
        invoice_date="2026-09-20",
        supplier="Apex Freight Services",
        customer="Summit Stores",
        items=[{"description": "Pallet Shipping", "quantity": 4, "unit_price": 125.0, "line_total": 500.0}],
        subtotal=500.0,
        tax=50.0,
        total=550.0,
        degrade=True,
        skew_deg=3.5,
    )
    proc_jpg = process_document_file(degraded_jpg, ".jpg")
    assert proc_jpg.page_count == 1
    assert proc_jpg.pages[0].extraction_method == "ocr"
    assert "Apex" in proc_jpg.pages[0].raw_text or "901" in proc_jpg.pages[0].raw_text

    tiff_path = tmp_path / "multi_scan.tiff"
    create_multipage_tiff(
        tiff_path,
        [
            ["INVOICE", "Supplier: Alpha Paper Co", "Invoice Number: INV-TIF-01", "Total: $120.00"],
            ["INVOICE", "Supplier: Beta Ink Co", "Invoice Number: INV-TIF-02", "Total: $240.00"],
        ],
    )
    proc_tiff = process_document_file(tiff_path, ".tiff")
    assert proc_tiff.page_count == 2
    assert "INV-TIF-01" in proc_tiff.pages[0].raw_text
    assert "INV-TIF-02" in proc_tiff.pages[1].raw_text


def test_multisheet_xlsx_and_semicolon_csv(tmp_path: Path):
    xlsx = tmp_path / "ledger.xlsx"
    create_multisheet_xlsx(
        xlsx,
        {
            "Invoices_Q4": [
                ["Invoice Number", "Invoice Date", "Supplier", "Customer", "Subtotal", "Tax", "Total", "Currency"],
                ["INV-XLS-01", "2026-10-01", "CloudScale Inc", "FinCorp", 200.0, 20.0, 220.0, "USD"],
            ],
            "Adjustments": [
                ["Invoice Number", "Invoice Date", "Supplier", "Customer", "Subtotal", "Tax", "Total", "Currency"],
                ["INV-XLS-02", "2026-10-05", "DataSync LLC", "FinCorp", 300.0, 30.0, 330.0, "USD"],
            ],
        },
    )
    proc_xlsx = process_document_file(xlsx, ".xlsx")
    assert proc_xlsx.page_count == 2
    assert proc_xlsx.pages[0].sheet_name == "Invoices_Q4"
    assert proc_xlsx.pages[1].sheet_name == "Adjustments"
    assert len(proc_xlsx.pages[0].structured_rows) == 1

    csv_path = tmp_path / "ledger_eu.csv"
    create_csv_file(
        csv_path,
        ["Invoice_No", "Date", "Vendor", "Customer", "Subtotal", "Tax", "Total", "Currency"],
        [["INV-CSV-88", "2026-11-01", "EuroParts GmbH", "FinCorp", "500.00", "95.00", "595.00", "EUR"]],
        delimiter=";",
        encoding="latin-1",
    )
    proc_csv = process_document_file(csv_path, ".csv")
    assert proc_csv.page_count == 1
    assert proc_csv.pages[0].structured_rows[0]["Vendor"] == "EuroParts GmbH"


def test_corrupted_and_empty_files_raise_cleanly(tmp_path: Path):
    bad_pdf = tmp_path / "corrupt.pdf"
    bad_pdf.write_bytes(b"%PDF-1.7\n%corrupted_garbage_bytes_without_xref")
    with pytest.raises(DocumentProcessingError):
        process_document_file(bad_pdf, ".pdf")

    bad_img = tmp_path / "corrupt.jpg"
    bad_img.write_bytes(b"\xff\xd8\xff\xe0not_really_a_jpeg")
    with pytest.raises(DocumentProcessingError):
        process_document_file(bad_img, ".jpg")

    bad_xlsx = tmp_path / "corrupt.xlsx"
    bad_xlsx.write_bytes(b"PK\x03\x04invalid_zip_archive")
    with pytest.raises(DocumentProcessingError):
        process_document_file(bad_xlsx, ".xlsx")

    empty_csv = tmp_path / "empty.csv"
    empty_csv.write_bytes(b"")
    with pytest.raises(DocumentProcessingError):
        process_document_file(empty_csv, ".csv")

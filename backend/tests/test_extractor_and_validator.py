from __future__ import annotations

from pathlib import Path

from app import database
from app.services.ai_extractor import extract_invoices_from_document
from app.services.document_processor import ProcessedDocument, ProcessedPage, process_document_file
from app.services.validator import run_cross_verification
from app.services.worker_queue import process_document_sync
from tests.helpers_dataset import (
    create_digital_invoice_pdf,
    create_multi_invoice_pdf,
    create_multisheet_xlsx,
)


def test_missing_fields_are_null_never_invented(tmp_path: Path):
    pdf_path = tmp_path / "incomplete.pdf"
    create_digital_invoice_pdf(
        pdf_path,
        invoice_number=None,
        invoice_date=None,
        supplier="Partial Supply Co",
        customer=None,
        items=[],
        subtotal=None,
        tax=None,
        total=250.0,
    )
    processed = process_document_file(pdf_path, ".pdf")
    invoices = extract_invoices_from_document(processed, "incomplete.pdf")
    assert len(invoices) == 1
    inv = invoices[0]
    assert inv.supplier_name == "Partial Supply Co"
    assert inv.total == 250.0
    assert inv.invoice_number is None
    assert inv.invoice_date is None
    assert inv.tax is None


def test_multi_invoice_pdf_segmentation():
    pages = [
        ProcessedPage(
            page_number=1,
            extraction_method="digital_pdf",
            raw_text="INVOICE\nSupplier: Vendor A\nInvoice Number: INV-A-10\nInvoice Date: 2026-01-10\nTotal: $100.00",
        ),
        ProcessedPage(
            page_number=2,
            extraction_method="digital_pdf",
            raw_text="INVOICE\nSupplier: Vendor B\nInvoice Number: INV-B-20\nInvoice Date: 2026-01-11\nTotal: $200.00",
        ),
    ]
    proc = ProcessedDocument(page_count=2, pages=pages)
    invoices = extract_invoices_from_document(proc, "batch.pdf")
    assert len(invoices) == 2
    assert invoices[0].invoice_number == "INV-A-10"
    assert invoices[1].invoice_number == "INV-B-20"


def test_validation_arithmetic_duplicate_and_cross_verify(isolated_env: Path):
    # 1. PDF with arithmetic mismatch (subtotal 100 + tax 10 != total 125) and line-item mismatch
    pdf_mismatch = isolated_env / "inv_mismatch.pdf"
    create_digital_invoice_pdf(
        pdf_mismatch,
        invoice_number="INV-2026-501",
        invoice_date="2026-08-12",
        supplier="Nova Tech Ltd",
        customer="Acorn Corp",
        items=[{"description": "API Seats", "quantity": 2, "unit_price": 45.0, "line_total": 100.0}],
        subtotal=100.0,
        tax=10.0,
        total=125.0,
    )

    # 2. Clean PDF that matches Excel
    pdf_clean = isolated_env / "inv_clean.pdf"
    create_digital_invoice_pdf(
        pdf_clean,
        invoice_number="INV-2026-502",
        invoice_date="2026-08-14",
        supplier="Bright Logistics",
        customer="Acorn Corp",
        items=[{"description": "Freight", "quantity": 1, "unit_price": 300.0, "line_total": 300.0}],
        subtotal=300.0,
        tax=30.0,
        total=330.0,
    )

    # 3. Duplicate PDF of INV-2026-502 with slightly different total to trigger BOTH duplicate & PDF-PDF mismatch
    pdf_dup = isolated_env / "inv_clean_copy.pdf"
    create_digital_invoice_pdf(
        pdf_dup,
        invoice_number="INV-2026-502",
        invoice_date="2026-08-14",
        supplier="Bright Logistics",
        customer="Acorn Corp",
        items=[{"description": "Freight", "quantity": 1, "unit_price": 350.0, "line_total": 350.0}],
        subtotal=350.0,
        tax=35.0,
        total=385.0,
    )

    # 4. Excel ledger containing INV-2026-502 (330.00) and INV-2026-501 (110.00 vs PDF 125.00)
    xlsx_ledger = isolated_env / "ledger.xlsx"
    create_multisheet_xlsx(
        xlsx_ledger,
        {
            "Ledger": [
                ["Invoice Number", "Invoice Date", "Supplier", "Customer", "Subtotal", "Tax", "Total", "Currency"],
                ["INV-2026-501", "2026-08-12", "Nova Tech Ltd", "Acorn Corp", 100.0, 10.0, 110.0, "USD"],
                ["INV-2026-502", "2026-08-14", "Bright Logistics", "Acorn Corp", 300.0, 30.0, 330.0, "USD"],
            ]
        },
    )

    db = database.SessionLocal()
    doc_ids = []
    for idx, (fpath, ext, mime) in enumerate(
        [
            (pdf_mismatch, ".pdf", "application/pdf"),
            (pdf_clean, ".pdf", "application/pdf"),
            (pdf_dup, ".pdf", "application/pdf"),
            (xlsx_ledger, ".xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        ]
    ):
        d = database.Document(
            id=f"doc-{idx}",
            filename=fpath.name,
            stored_path=str(fpath),
            file_extension=ext,
            mime_type=mime,
            file_size_bytes=fpath.stat().st_size,
            file_sha256=f"hash-{idx}",
            status="queued",
        )
        db.add(d)
        doc_ids.append(d.id)
    db.commit()
    db.close()

    for did in doc_ids:
        process_document_sync(did)

    db = database.SessionLocal()
    try:
        d0 = db.get(database.Document, "doc-0")
        assert d0.status == "needs_review"
        rules_d0 = {e.rule_code for e in d0.validation_errors}
        assert "LINE_ITEM_CALC_MISMATCH" in rules_d0
        assert "SUBTOTAL_TAX_TOTAL_MISMATCH" in rules_d0

        d2 = db.get(database.Document, "doc-2")
        rules_d2 = {e.rule_code for e in d2.validation_errors}
        assert "DUPLICATE_INVOICE" in rules_d2

        cv_results = run_cross_verification(db)
        db.commit()
        pdf_pdf = [r for r in cv_results if r.verification_type == "pdf_pdf"]
        pdf_excel = [r for r in cv_results if r.verification_type == "pdf_excel"]
        assert any(r.status == "mismatch" and r.match_key == "INV-2026-502" for r in pdf_pdf)
        assert any(r.status == "matched" and r.match_key == "INV-2026-502" for r in pdf_excel)
        assert any(r.status == "mismatch" and r.match_key == "INV-2026-501" for r in pdf_excel)
    finally:
        db.close()

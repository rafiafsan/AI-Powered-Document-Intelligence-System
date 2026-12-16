from __future__ import annotations

import json
from typing import Dict

from sqlalchemy.orm import Session

from app.database import CrossVerificationResult, Document, ExtractedInvoice
from app.schemas import (
    CrossVerificationOut,
    DocumentDetailOut,
    DocumentSummaryOut,
    ExtractedInvoiceOut,
    LineItemSchema,
    ProcessingHistoryOut,
    ValidationErrorOut,
)


def serialize_invoice(inv: ExtractedInvoice) -> ExtractedInvoiceOut:
    try:
        conf = json.loads(inv.confidence_json or "{}")
    except Exception:
        conf = {}
    return ExtractedInvoiceOut(
        id=inv.id,
        document_id=inv.document_id,
        record_index=inv.record_index,
        source_page_start=inv.source_page_start,
        source_page_end=inv.source_page_end,
        invoice_number=inv.invoice_number,
        invoice_date=inv.invoice_date,
        supplier_name=inv.supplier_name,
        customer_name=inv.customer_name,
        subtotal=inv.subtotal,
        tax=inv.tax,
        total=inv.total,
        currency=inv.currency,
        extraction_source=inv.extraction_source,
        confidence_json=conf,
        needs_review=inv.needs_review,
        verified_by_human=inv.verified_by_human,
        line_items=[
            LineItemSchema(
                id=li.id,
                line_index=li.line_index,
                description=li.description,
                quantity=li.quantity,
                unit_price=li.unit_price,
                line_total=li.line_total,
            )
            for li in inv.line_items
        ],
        created_at=inv.created_at,
        updated_at=inv.updated_at,
    )


def serialize_document_summary(doc: Document) -> DocumentSummaryOut:
    primary = doc.invoices[0] if doc.invoices else None
    unresolved_errors = [e for e in doc.validation_errors if not e.resolved]
    needs_rev = doc.status == "needs_review" or any(inv.needs_review for inv in doc.invoices)
    return DocumentSummaryOut(
        id=doc.id,
        filename=doc.filename,
        file_extension=doc.file_extension,
        mime_type=doc.mime_type,
        file_size_bytes=doc.file_size_bytes,
        file_sha256=doc.file_sha256,
        page_count=doc.page_count,
        status=doc.status,
        progress_pct=doc.progress_pct,
        processing_ms=doc.processing_ms,
        error_message=doc.error_message,
        uploaded_at=doc.uploaded_at,
        processed_at=doc.processed_at,
        invoice_count=len(doc.invoices),
        error_count=len(unresolved_errors),
        primary_invoice_number=primary.invoice_number if primary else None,
        primary_supplier=primary.supplier_name if primary else None,
        primary_total=primary.total if primary else None,
        primary_currency=primary.currency if primary else None,
        needs_review=needs_rev,
    )


def serialize_cross_verification(
    rec: CrossVerificationResult, filename_map: Dict[str, str]
) -> CrossVerificationOut:
    try:
        diffs = json.loads(rec.discrepancies_json or "[]")
    except Exception:
        diffs = []
    return CrossVerificationOut(
        id=rec.id,
        source_document_id=rec.source_document_id,
        target_document_id=rec.target_document_id,
        source_filename=filename_map.get(rec.source_document_id),
        target_filename=filename_map.get(rec.target_document_id),
        source_invoice_id=rec.source_invoice_id,
        target_invoice_id=rec.target_invoice_id,
        verification_type=rec.verification_type,
        match_key=rec.match_key,
        status=rec.status,
        discrepancies_json=diffs,
        created_at=rec.created_at,
    )


def serialize_document_detail(db: Session, doc: Document) -> DocumentDetailOut:
    summary = serialize_document_summary(doc)
    cv_rows = (
        db.query(CrossVerificationResult)
        .filter(
            (CrossVerificationResult.source_document_id == doc.id)
            | (CrossVerificationResult.target_document_id == doc.id)
        )
        .all()
    )
    doc_ids = {r.source_document_id for r in cv_rows} | {r.target_document_id for r in cv_rows}
    filename_map = {}
    if doc_ids:
        for d in db.query(Document).filter(Document.id.in_(list(doc_ids))).all():
            filename_map[d.id] = d.filename

    return DocumentDetailOut(
        **summary.model_dump(),
        invoices=[serialize_invoice(inv) for inv in doc.invoices],
        validation_errors=[
            ValidationErrorOut(
                id=e.id,
                document_id=e.document_id,
                invoice_id=e.invoice_id,
                rule_code=e.rule_code,
                severity=e.severity,
                field_name=e.field_name,
                message=e.message,
                expected_value=e.expected_value,
                actual_value=e.actual_value,
                resolved=e.resolved,
                created_at=e.created_at,
            )
            for e in doc.validation_errors
        ],
        history=[
            ProcessingHistoryOut(
                id=h.id,
                document_id=h.document_id,
                event_type=h.event_type,
                status=h.status,
                actor=h.actor,
                message=h.message,
                details_json=json.loads(h.details_json or "{}"),
                created_at=h.created_at,
            )
            for h in doc.history
        ],
        cross_verifications=[serialize_cross_verification(r, filename_map) for r in cv_rows],
    )

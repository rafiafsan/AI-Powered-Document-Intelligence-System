from __future__ import annotations

import uuid
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy.orm import Session

from app.config import settings
from app.database import (
    Document,
    DocumentPage,
    ExtractedInvoice,
    InvoiceLineItem,
    add_history,
    get_db,
    sync_document_fts,
)
from app.routers.serializers import (
    serialize_document_detail,
    serialize_document_summary,
    serialize_invoice,
)
from app.schemas import (
    DocumentDetailOut,
    DocumentPageOut,
    DocumentStatusOut,
    DocumentSummaryOut,
    ExtractedInvoiceOut,
    ManualCorrectionIn,
    UploadResponse,
)
from app.services.search_engine import upsert_document_embedding
from app.services.security import (
    compute_sha256,
    safe_storage_path,
    validate_upload,
    verify_api_key,
)
from app.services.validator import validate_document_invoices
from app.services.worker_queue import worker_pool

router = APIRouter(prefix="/api/documents", tags=["documents"], dependencies=[Depends(verify_api_key)])


@router.post("/upload", response_model=UploadResponse, status_code=status.HTTP_202_ACCEPTED)
async def upload_documents(
    files: List[UploadFile] = File(...),
    db: Session = Depends(get_db),
) -> UploadResponse:
    if not files:
        raise HTTPException(status_code=400, detail="No files provided")
    if len(files) > settings.max_files_per_upload:
        raise HTTPException(
            status_code=400,
            detail=f"Maximum {settings.max_files_per_upload} files allowed per upload batch",
        )

    uploaded_out: List[DocumentStatusOut] = []
    rejected_out: List[dict[str, str]] = []
    enqueue_ids: List[str] = []

    for upload in files:
        content = await upload.read()
        orig_name = upload.filename or "unnamed"
        try:
            safe_name, ext, mime_type = validate_upload(orig_name, content)
        except ValueError as exc:
            rejected_out.append({"filename": orig_name, "reason": str(exc)})
            continue

        doc_id = str(uuid.uuid4())
        stored_path = safe_storage_path(doc_id, ext)
        stored_path.write_bytes(content)

        doc = Document(
            id=doc_id,
            filename=safe_name,
            stored_path=str(stored_path),
            file_extension=ext,
            mime_type=mime_type,
            file_size_bytes=len(content),
            file_sha256=compute_sha256(content),
            page_count=0,
            status="queued",
            progress_pct=0,
        )
        db.add(doc)
        add_history(
            db,
            doc.id,
            "uploaded",
            "queued",
            f"Uploaded '{safe_name}' ({len(content)} bytes) and queued for background processing",
        )
        enqueue_ids.append(doc.id)
        uploaded_out.append(
            DocumentStatusOut(
                id=doc.id,
                filename=doc.filename,
                status=doc.status,
                progress_pct=doc.progress_pct,
                page_count=doc.page_count,
                processing_ms=doc.processing_ms,
                error_message=doc.error_message,
            )
        )

    if enqueue_ids:
        db.commit()
        for doc_id in enqueue_ids:
            worker_pool.enqueue(doc_id)

    if not uploaded_out and rejected_out:
        raise HTTPException(status_code=400, detail={"message": "All uploaded files were rejected", "rejected": rejected_out})

    return UploadResponse(uploaded=uploaded_out, rejected=rejected_out)


@router.get("", response_model=List[DocumentSummaryOut])
def list_documents(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    file_type: Optional[str] = Query(default=None),
    needs_review: Optional[bool] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> List[DocumentSummaryOut]:
    q = db.query(Document)
    if status_filter:
        q = q.filter(Document.status == status_filter)
    if file_type:
        ext = file_type if file_type.startswith(".") else f".{file_type}"
        q = q.filter(Document.file_extension == ext.lower())
    docs = q.order_by(Document.uploaded_at.desc()).offset(offset).limit(limit).all()
    summaries = [serialize_document_summary(d) for d in docs]
    if needs_review is not None:
        summaries = [s for s in summaries if s.needs_review == needs_review]
    return summaries


@router.get("/{document_id}", response_model=DocumentDetailOut)
def get_document(document_id: str, db: Session = Depends(get_db)) -> DocumentDetailOut:
    doc = db.get(Document, document_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    return serialize_document_detail(db, doc)


@router.get("/{document_id}/status", response_model=DocumentStatusOut)
def get_document_status(document_id: str, db: Session = Depends(get_db)) -> DocumentStatusOut:
    doc = db.get(Document, document_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    return DocumentStatusOut(
        id=doc.id,
        filename=doc.filename,
        status=doc.status,
        progress_pct=doc.progress_pct,
        page_count=doc.page_count,
        processing_ms=doc.processing_ms,
        error_message=doc.error_message,
    )


@router.get("/{document_id}/pages", response_model=List[DocumentPageOut])
def get_document_pages(
    document_id: str,
    page_from: int = Query(default=1, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> List[DocumentPageOut]:
    doc = db.get(Document, document_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    pages = (
        db.query(DocumentPage)
        .filter(DocumentPage.document_id == document_id, DocumentPage.page_number >= page_from)
        .order_by(DocumentPage.page_number.asc())
        .limit(limit)
        .all()
    )
    return [
        DocumentPageOut(
            id=p.id,
            page_number=p.page_number,
            sheet_name=p.sheet_name,
            extraction_method=p.extraction_method,
            raw_text=p.raw_text,
            ocr_confidence=p.ocr_confidence,
        )
        for p in pages
    ]


@router.patch("/{document_id}/invoices/{invoice_id}", response_model=ExtractedInvoiceOut)
def correct_invoice(
    document_id: str,
    invoice_id: str,
    payload: ManualCorrectionIn,
    db: Session = Depends(get_db),
) -> ExtractedInvoiceOut:
    doc = db.get(Document, document_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    inv = db.get(ExtractedInvoice, invoice_id)
    if inv is None or inv.document_id != document_id:
        raise HTTPException(status_code=404, detail="Extracted invoice not found for document")

    changed_fields: dict[str, dict[str, object]] = {}
    for field in ("invoice_number", "invoice_date", "supplier_name", "customer_name", "subtotal", "tax", "total", "currency"):
        new_val = getattr(payload, field)
        old_val = getattr(inv, field)
        if new_val != old_val:
            changed_fields[field] = {"old": old_val, "new": new_val}
            setattr(inv, field, new_val)

    if payload.line_items is not None:
        db.query(InvoiceLineItem).filter(InvoiceLineItem.invoice_id == inv.id).delete()
        db.flush()
        for idx, li in enumerate(payload.line_items):
            db.add(
                InvoiceLineItem(
                    invoice_id=inv.id,
                    line_index=idx,
                    description=li.description,
                    quantity=li.quantity,
                    unit_price=li.unit_price,
                    line_total=li.line_total,
                )
            )
        changed_fields["line_items"] = {"count": len(payload.line_items)}

    inv.verified_by_human = True
    db.flush()
    db.refresh(inv)

    # Re-run validation and search indexing automatically after manual correction
    err_count, needs_review = validate_document_invoices(db, doc)
    doc.status = "needs_review" if needs_review else "completed"
    upsert_document_embedding(db, doc)
    sync_document_fts(db, doc.id)

    add_history(
        db,
        doc.id,
        "corrected",
        doc.status,
        f"Manual correction saved by '{payload.actor}'. Remaining validation issues: {err_count}",
        actor=payload.actor,
        details={"changed_fields": changed_fields, "comment": payload.comment},
    )
    db.commit()
    db.refresh(inv)
    return serialize_invoice(inv)


@router.post("/{document_id}/reprocess", response_model=DocumentStatusOut, status_code=status.HTTP_202_ACCEPTED)
def reprocess_document(document_id: str, db: Session = Depends(get_db)) -> DocumentStatusOut:
    doc = db.get(Document, document_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")

    doc.status = "queued"
    doc.progress_pct = 0
    doc.error_message = None
    add_history(db, doc.id, "retried", "queued", "Document queued for reprocessing")
    db.commit()
    db.refresh(doc)

    worker_pool.enqueue(doc.id)
    return DocumentStatusOut(
        id=doc.id,
        filename=doc.filename,
        status=doc.status,
        progress_pct=doc.progress_pct,
        page_count=doc.page_count,
        processing_ms=doc.processing_ms,
        error_message=doc.error_message,
    )


@router.post("/reprocess-failed", response_model=List[DocumentStatusOut], status_code=status.HTTP_202_ACCEPTED)
def reprocess_all_failed(db: Session = Depends(get_db)) -> List[DocumentStatusOut]:
    failed_docs = db.query(Document).filter(Document.status == "failed").all()
    queued: List[DocumentStatusOut] = []
    for doc in failed_docs:
        doc.status = "queued"
        doc.progress_pct = 0
        doc.error_message = None
        add_history(db, doc.id, "retried", "queued", "Batch failed-job reprocessing triggered")
        queued.append(
            DocumentStatusOut(
                id=doc.id,
                filename=doc.filename,
                status=doc.status,
                progress_pct=doc.progress_pct,
                page_count=doc.page_count,
                processing_ms=doc.processing_ms,
                error_message=doc.error_message,
            )
        )
    db.commit()
    for item in queued:
        worker_pool.enqueue(item.id)
    return queued


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(document_id: str, db: Session = Depends(get_db)) -> None:
    doc = db.get(Document, document_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    stored = Path(doc.stored_path)
    db.delete(doc)
    sync_document_fts(db, document_id)
    db.commit()
    if stored.exists():
        try:
            stored.unlink()
        except OSError:
            pass

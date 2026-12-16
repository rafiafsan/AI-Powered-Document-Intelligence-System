from __future__ import annotations

import json
import logging
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Dict

from app import database
from app.config import settings
from app.database import (
    Document,
    DocumentPage,
    ExtractedInvoice,
    InvoiceLineItem,
    add_history,
    sync_document_fts,
    utcnow,
)
from app.services.ai_extractor import extract_invoices_from_document
from app.services.document_processor import DocumentProcessingError, process_document_file
from app.services.search_engine import upsert_document_embedding
from app.services.validator import validate_document_invoices

logger = logging.getLogger(__name__)
_sqlite_write_lock = threading.Lock()


def _commit_db(db) -> None:
    if settings.database_url.startswith("sqlite"):
        with _sqlite_write_lock:
            db.commit()
    else:
        db.commit()


def process_document_sync(document_id: str) -> None:
    """Execute the full document processing, AI extraction, validation, and indexing pipeline."""
    started = time.perf_counter()

    # Phase 1: Mark processing & fetch metadata in a short-lived DB transaction
    stored_path: Path
    ext: str
    filename: str
    with _sqlite_write_lock:
        db = database.SessionLocal()
        try:
            doc = db.get(Document, document_id)
            if doc is None:
                return
            stored_path = Path(doc.stored_path)
            ext = doc.file_extension
            filename = doc.filename
            doc.status = "processing"
            doc.progress_pct = 5
            doc.error_message = None
            add_history(db, doc.id, "processing", "processing", "Started background document processing pipeline")
            db.commit()
        finally:
            db.close()

    try:
        def on_progress(done_pages: int, total_pages: int) -> None:
            if total_pages <= 0 or (done_pages < total_pages and done_pages % 50 != 0):
                return
            pct = 10 + int(55 * (done_pages / total_pages))
            with _sqlite_write_lock:
                p_db = database.SessionLocal()
                try:
                    d_row = p_db.get(Document, document_id)
                    if d_row:
                        d_row.page_count = total_pages
                        d_row.progress_pct = min(65, pct)
                        p_db.commit()
                except Exception:
                    p_db.rollback()
                finally:
                    p_db.close()

        # Task 1 & 2: Run CPU/OCR/LLM work with zero DB locks held
        processed = process_document_file(
            stored_path,
            ext,
            progress_callback=on_progress,
        )
        extracted_list = extract_invoices_from_document(processed, filename=filename)

        # Phase 2: Persist pages, extracted invoices, validation, and search index atomically
        with _sqlite_write_lock:
            db = database.SessionLocal()
            try:
                doc = db.get(Document, document_id)
                if doc is None:
                    return
                db.query(DocumentPage).filter(DocumentPage.document_id == doc.id).delete()
                db.query(ExtractedInvoice).filter(ExtractedInvoice.document_id == doc.id).delete()
                db.flush()

                doc.page_count = processed.page_count
                doc.progress_pct = 70
                for page in processed.pages:
                    db.add(
                        DocumentPage(
                            document_id=doc.id,
                            page_number=page.page_number,
                            sheet_name=page.sheet_name,
                            extraction_method=page.extraction_method,
                            raw_text=page.raw_text,
                            ocr_confidence=page.ocr_confidence,
                        )
                    )
                db.flush()

                for ext_inv in extracted_list:
                    inv_row = ExtractedInvoice(
                        document_id=doc.id,
                        record_index=ext_inv.record_index,
                        source_page_start=ext_inv.source_page_start,
                        source_page_end=ext_inv.source_page_end,
                        invoice_number=ext_inv.invoice_number,
                        invoice_date=ext_inv.invoice_date,
                        supplier_name=ext_inv.supplier_name,
                        customer_name=ext_inv.customer_name,
                        subtotal=ext_inv.subtotal,
                        tax=ext_inv.tax,
                        total=ext_inv.total,
                        currency=ext_inv.currency,
                        extraction_source=ext_inv.extraction_source,
                        confidence_json=json.dumps(ext_inv.confidence_json),
                        raw_ai_json=json.dumps(ext_inv.raw_ai_json),
                        needs_review=False,
                        verified_by_human=False,
                    )
                    db.add(inv_row)
                    db.flush()
                    for li in ext_inv.line_items:
                        db.add(
                            InvoiceLineItem(
                                invoice_id=inv_row.id,
                                line_index=li.line_index,
                                description=li.description,
                                quantity=li.quantity,
                                unit_price=li.unit_price,
                                line_total=li.line_total,
                            )
                        )

                doc.progress_pct = 85
                add_history(
                    db,
                    doc.id,
                    "extracted",
                    "processing",
                    f"Extracted {len(extracted_list)} structured invoice record(s) from {processed.page_count} page(s)/sheet(s)",
                    details={"records": len(extracted_list), "pages": processed.page_count},
                )
                db.flush()

                # Task 3: Data Validation
                err_count, needs_review = validate_document_invoices(db, doc)
                doc.progress_pct = 92

                # Task 5: Search Indexing (FTS5 + Dense Embedding)
                upsert_document_embedding(db, doc)
                sync_document_fts(db, doc.id)

                elapsed_ms = int((time.perf_counter() - started) * 1000)
                doc.processing_ms = elapsed_ms
                doc.processed_at = utcnow()
                doc.progress_pct = 100
                doc.status = "needs_review" if needs_review else "completed"

                add_history(
                    db,
                    doc.id,
                    "validated",
                    doc.status,
                    f"Validation finished with {err_count} issue(s); final status '{doc.status}' in {elapsed_ms} ms",
                    details={"validation_issues": err_count, "processing_ms": elapsed_ms},
                )
                db.commit()
            finally:
                db.close()

    except DocumentProcessingError as exc:
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        with _sqlite_write_lock:
            db = database.SessionLocal()
            try:
                doc = db.get(Document, document_id)
                if doc:
                    doc.status = "failed"
                    doc.progress_pct = 100
                    doc.processing_ms = elapsed_ms
                    doc.error_message = str(exc)
                    doc.processed_at = utcnow()
                    add_history(db, doc.id, "failed", "failed", f"Processing failed: {exc}")
                    db.commit()
            finally:
                db.close()
    except Exception as exc:
        logger.exception("Unexpected error processing document %s", document_id)
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        with _sqlite_write_lock:
            db = database.SessionLocal()
            try:
                doc = db.get(Document, document_id)
                if doc:
                    doc.status = "failed"
                    doc.progress_pct = 100
                    doc.processing_ms = elapsed_ms
                    doc.error_message = f"Internal pipeline error: {exc}"
                    doc.processed_at = utcnow()
                    add_history(db, doc.id, "failed", "failed", f"Unexpected error: {exc}")
                    db.commit()
            finally:
                db.close()


class BackgroundWorkerPool:
    """Thread-pool background job queue backed by persistent SQLite/PostgreSQL document states."""

    def __init__(self, max_workers: int = settings.worker_concurrency) -> None:
        self.max_workers = max_workers
        self._lock = threading.Lock()
        self.executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="doc-worker")
        self.futures: Dict[str, Future] = {}

    def ensure_started(self) -> None:
        with self._lock:
            if getattr(self.executor, "_shutdown", False):
                self.executor = ThreadPoolExecutor(max_workers=self.max_workers, thread_name_prefix="doc-worker")

    def enqueue(self, document_id: str) -> None:
        self.ensure_started()
        fut = self.executor.submit(process_document_sync, document_id)
        self.futures[document_id] = fut

    def recover_pending_jobs(self) -> int:
        self.ensure_started()
        db = database.SessionLocal()
        try:
            pending = (
                db.query(Document)
                .filter(Document.status.in_(["queued", "processing"]))
                .all()
            )
            ids = []
            for d in pending:
                d.status = "queued"
                d.progress_pct = 0
                ids.append(d.id)
            _commit_db(db)
            for did in ids:
                self.enqueue(did)
            return len(ids)
        finally:
            db.close()

    def shutdown(self) -> None:
        with self._lock:
            self.executor.shutdown(wait=True)


worker_pool = BackgroundWorkerPool()

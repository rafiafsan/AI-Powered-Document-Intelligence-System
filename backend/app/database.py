from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Generator

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    create_engine,
    event,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Session, relationship, sessionmaker
from sqlalchemy.pool import NullPool

from app.config import settings


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _prepare_sqlite_dir() -> None:
    if settings.database_url.startswith("sqlite:///"):
        db_file = settings.database_url.replace("sqlite:///", "", 1)
        if db_file != ":memory:":
            Path(db_file).parent.mkdir(parents=True, exist_ok=True)


_prepare_sqlite_dir()

connect_args = {}
engine_kwargs = {"pool_pre_ping": True, "future": True}
if settings.database_url.startswith("sqlite"):
    connect_args = {"check_same_thread": False, "timeout": 30}
    engine_kwargs["poolclass"] = NullPool

engine = create_engine(
    settings.database_url,
    connect_args=connect_args,
    **engine_kwargs,
)

if settings.database_url.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def _set_sqlite_pragmas(dbapi_conn, _connection_record) -> None:
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA synchronous=NORMAL;")
        cursor.execute("PRAGMA busy_timeout=30000;")
        cursor.execute("PRAGMA foreign_keys=ON;")
        cursor.close()


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)


class Base(DeclarativeBase):
    pass


class Document(Base):
    __tablename__ = "documents"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    filename = Column(String(512), nullable=False)
    stored_path = Column(Text, nullable=False)
    file_extension = Column(String(16), nullable=False)
    mime_type = Column(String(128), nullable=False)
    file_size_bytes = Column(Integer, nullable=False)
    file_sha256 = Column(String(64), nullable=False, index=True)
    page_count = Column(Integer, nullable=False, default=0)
    status = Column(String(32), nullable=False, default="queued", index=True)
    progress_pct = Column(Integer, nullable=False, default=0)
    processing_ms = Column(Integer, nullable=True)
    error_message = Column(Text, nullable=True)
    uploaded_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    processed_at = Column(DateTime(timezone=True), nullable=True)

    pages = relationship(
        "DocumentPage", back_populates="document", cascade="all, delete-orphan", order_by="DocumentPage.page_number"
    )
    invoices = relationship(
        "ExtractedInvoice", back_populates="document", cascade="all, delete-orphan", order_by="ExtractedInvoice.record_index"
    )
    validation_errors = relationship(
        "ValidationErrorRecord", back_populates="document", cascade="all, delete-orphan"
    )
    history = relationship(
        "ProcessingHistory", back_populates="document", cascade="all, delete-orphan", order_by="ProcessingHistory.created_at.desc()"
    )
    embedding = relationship(
        "DocumentEmbedding", back_populates="document", cascade="all, delete-orphan", uselist=False
    )


class DocumentPage(Base):
    __tablename__ = "document_pages"

    id = Column(Integer, primary_key=True, autoincrement=True)
    document_id = Column(String(36), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    page_number = Column(Integer, nullable=False)
    sheet_name = Column(String(256), nullable=True)
    extraction_method = Column(String(32), nullable=False)
    raw_text = Column(Text, nullable=False, default="")
    ocr_confidence = Column(Float, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

    document = relationship("Document", back_populates="pages")


class ExtractedInvoice(Base):
    __tablename__ = "extracted_invoices"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    document_id = Column(String(36), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    record_index = Column(Integer, nullable=False, default=0)
    source_page_start = Column(Integer, nullable=True)
    source_page_end = Column(Integer, nullable=True)
    invoice_number = Column(String(128), nullable=True, index=True)
    invoice_date = Column(String(32), nullable=True)
    supplier_name = Column(String(256), nullable=True, index=True)
    customer_name = Column(String(256), nullable=True)
    subtotal = Column(Float, nullable=True)
    tax = Column(Float, nullable=True)
    total = Column(Float, nullable=True)
    currency = Column(String(16), nullable=True)
    extraction_source = Column(String(32), nullable=False, default="hybrid_local")
    confidence_json = Column(Text, nullable=False, default="{}")
    raw_ai_json = Column(Text, nullable=False, default="{}")
    needs_review = Column(Boolean, nullable=False, default=False, index=True)
    verified_by_human = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    document = relationship("Document", back_populates="invoices")
    line_items = relationship(
        "InvoiceLineItem", back_populates="invoice", cascade="all, delete-orphan", order_by="InvoiceLineItem.line_index"
    )
    validation_errors = relationship(
        "ValidationErrorRecord", back_populates="invoice", cascade="all, delete-orphan"
    )


class InvoiceLineItem(Base):
    __tablename__ = "invoice_line_items"

    id = Column(Integer, primary_key=True, autoincrement=True)
    invoice_id = Column(String(36), ForeignKey("extracted_invoices.id", ondelete="CASCADE"), nullable=False, index=True)
    line_index = Column(Integer, nullable=False, default=0)
    description = Column(Text, nullable=True)
    quantity = Column(Float, nullable=True)
    unit_price = Column(Float, nullable=True)
    line_total = Column(Float, nullable=True)

    invoice = relationship("ExtractedInvoice", back_populates="line_items")


class ValidationErrorRecord(Base):
    __tablename__ = "validation_errors"

    id = Column(Integer, primary_key=True, autoincrement=True)
    document_id = Column(String(36), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    invoice_id = Column(String(36), ForeignKey("extracted_invoices.id", ondelete="CASCADE"), nullable=True, index=True)
    rule_code = Column(String(64), nullable=False)
    severity = Column(String(16), nullable=False)  # error | warning | info
    field_name = Column(String(64), nullable=True)
    message = Column(Text, nullable=False)
    expected_value = Column(Text, nullable=True)
    actual_value = Column(Text, nullable=True)
    resolved = Column(Boolean, nullable=False, default=False, index=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

    document = relationship("Document", back_populates="validation_errors")
    invoice = relationship("ExtractedInvoice", back_populates="validation_errors")


class CrossVerificationResult(Base):
    __tablename__ = "cross_verification_results"

    id = Column(Integer, primary_key=True, autoincrement=True)
    source_document_id = Column(String(36), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    target_document_id = Column(String(36), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    source_invoice_id = Column(String(36), ForeignKey("extracted_invoices.id", ondelete="CASCADE"), nullable=True)
    target_invoice_id = Column(String(36), ForeignKey("extracted_invoices.id", ondelete="CASCADE"), nullable=True)
    verification_type = Column(String(32), nullable=False)  # pdf_pdf | pdf_excel
    match_key = Column(String(256), nullable=False)
    status = Column(String(32), nullable=False, index=True)  # matched | mismatch | missing_counterpart
    discrepancies_json = Column(Text, nullable=False, default="[]")
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class ProcessingHistory(Base):
    __tablename__ = "processing_history"

    id = Column(Integer, primary_key=True, autoincrement=True)
    document_id = Column(String(36), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    event_type = Column(String(64), nullable=False)
    status = Column(String(32), nullable=False)
    actor = Column(String(128), nullable=False, default="system")
    message = Column(Text, nullable=False)
    details_json = Column(Text, nullable=False, default="{}")
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

    document = relationship("Document", back_populates="history")


class DocumentEmbedding(Base):
    __tablename__ = "document_embeddings"

    document_id = Column(String(36), ForeignKey("documents.id", ondelete="CASCADE"), primary_key=True)
    model_name = Column(String(128), nullable=False)
    vector_json = Column(Text, nullable=False)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    document = relationship("Document", back_populates="embedding")


def init_db() -> None:
    Base.metadata.create_all(bind=engine)
    if settings.database_url.startswith("sqlite"):
        with engine.begin() as conn:
            conn.execute(
                text(
                    """
                    CREATE VIRTUAL TABLE IF NOT EXISTS documents_fts USING fts5(
                        document_id UNINDEXED,
                        filename,
                        suppliers,
                        invoice_numbers,
                        content
                    );
                    """
                )
            )


def sync_document_fts(db: Session, document_id: str) -> None:
    if not settings.database_url.startswith("sqlite"):
        return
    doc = db.get(Document, document_id)
    if doc is None:
        db.execute(text("DELETE FROM documents_fts WHERE document_id = :doc_id"), {"doc_id": document_id})
        return
    suppliers = " ".join({inv.supplier_name for inv in doc.invoices if inv.supplier_name})
    invoice_numbers = " ".join({inv.invoice_number for inv in doc.invoices if inv.invoice_number})
    # Cap indexed content per document to keep FTS fast even on 1000-page PDFs
    raw_chunks = [p.raw_text for p in doc.pages if p.raw_text]
    combined = "\n".join(raw_chunks)
    if len(combined) > 500_000:
        combined = combined[:500_000]
    db.execute(text("DELETE FROM documents_fts WHERE document_id = :doc_id"), {"doc_id": document_id})
    db.execute(
        text(
            """
            INSERT INTO documents_fts (document_id, filename, suppliers, invoice_numbers, content)
            VALUES (:doc_id, :filename, :suppliers, :invoice_numbers, :content)
            """
        ),
        {
            "doc_id": document_id,
            "filename": doc.filename or "",
            "suppliers": suppliers,
            "invoice_numbers": invoice_numbers,
            "content": combined,
        },
    )


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def add_history(
    db: Session,
    document_id: str,
    event_type: str,
    status: str,
    message: str,
    actor: str = "system",
    details: dict | None = None,
) -> None:
    entry = ProcessingHistory(
        document_id=document_id,
        event_type=event_type,
        status=status,
        actor=actor,
        message=message,
        details_json=json.dumps(details or {}),
    )
    db.add(entry)

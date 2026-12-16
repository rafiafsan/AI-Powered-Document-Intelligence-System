from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class LineItemSchema(BaseModel):
    id: Optional[int] = None
    line_index: int = 0
    description: Optional[str] = None
    quantity: Optional[float] = None
    unit_price: Optional[float] = None
    line_total: Optional[float] = None


class ExtractedInvoiceOut(BaseModel):
    id: str
    document_id: str
    record_index: int
    source_page_start: Optional[int] = None
    source_page_end: Optional[int] = None
    invoice_number: Optional[str] = None
    invoice_date: Optional[str] = None
    supplier_name: Optional[str] = None
    customer_name: Optional[str] = None
    subtotal: Optional[float] = None
    tax: Optional[float] = None
    total: Optional[float] = None
    currency: Optional[str] = None
    extraction_source: str
    confidence_json: Dict[str, float] = Field(default_factory=dict)
    needs_review: bool = False
    verified_by_human: bool = False
    line_items: List[LineItemSchema] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class ValidationErrorOut(BaseModel):
    id: int
    document_id: str
    invoice_id: Optional[str] = None
    rule_code: str
    severity: str
    field_name: Optional[str] = None
    message: str
    expected_value: Optional[str] = None
    actual_value: Optional[str] = None
    resolved: bool = False
    created_at: datetime


class ProcessingHistoryOut(BaseModel):
    id: int
    document_id: str
    event_type: str
    status: str
    actor: str
    message: str
    details_json: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class DocumentPageOut(BaseModel):
    id: int
    page_number: int
    sheet_name: Optional[str] = None
    extraction_method: str
    raw_text: str
    ocr_confidence: Optional[float] = None


class CrossVerificationOut(BaseModel):
    id: int
    source_document_id: str
    target_document_id: str
    source_filename: Optional[str] = None
    target_filename: Optional[str] = None
    source_invoice_id: Optional[str] = None
    target_invoice_id: Optional[str] = None
    verification_type: str
    match_key: str
    status: str
    discrepancies_json: List[Dict[str, Any]] = Field(default_factory=list)
    created_at: datetime


class DocumentSummaryOut(BaseModel):
    id: str
    filename: str
    file_extension: str
    mime_type: str
    file_size_bytes: int
    file_sha256: str
    page_count: int
    status: str
    progress_pct: int
    processing_ms: Optional[int] = None
    error_message: Optional[str] = None
    uploaded_at: datetime
    processed_at: Optional[datetime] = None
    invoice_count: int = 0
    error_count: int = 0
    primary_invoice_number: Optional[str] = None
    primary_supplier: Optional[str] = None
    primary_total: Optional[float] = None
    primary_currency: Optional[str] = None
    needs_review: bool = False


class DocumentDetailOut(DocumentSummaryOut):
    invoices: List[ExtractedInvoiceOut] = Field(default_factory=list)
    validation_errors: List[ValidationErrorOut] = Field(default_factory=list)
    history: List[ProcessingHistoryOut] = Field(default_factory=list)
    cross_verifications: List[CrossVerificationOut] = Field(default_factory=list)


class DocumentStatusOut(BaseModel):
    id: str
    filename: str
    status: str
    progress_pct: int
    page_count: int
    processing_ms: Optional[int] = None
    error_message: Optional[str] = None


class UploadResponse(BaseModel):
    uploaded: List[DocumentStatusOut]
    rejected: List[Dict[str, str]] = Field(default_factory=list)


class ManualCorrectionIn(BaseModel):
    invoice_number: Optional[str] = None
    invoice_date: Optional[str] = None
    supplier_name: Optional[str] = None
    customer_name: Optional[str] = None
    subtotal: Optional[float] = None
    tax: Optional[float] = None
    total: Optional[float] = None
    currency: Optional[str] = None
    line_items: Optional[List[LineItemSchema]] = None
    actor: str = "reviewer"
    comment: Optional[str] = None


class SearchResultItem(BaseModel):
    document: DocumentSummaryOut
    score: float
    match_reason: str
    snippet: str = ""


class SearchResponse(BaseModel):
    query: str
    mode: str
    total: int
    results: List[SearchResultItem]


class DashboardStatsOut(BaseModel):
    total_documents: int
    queued: int
    processing: int
    completed: int
    needs_review: int
    failed: int
    total_pages_processed: int
    total_invoices_extracted: int
    unresolved_validation_errors: int
    cross_verification_mismatches: int
    avg_processing_ms: Optional[float] = None

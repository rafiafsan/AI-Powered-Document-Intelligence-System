-- Production PostgreSQL + pgvector Schema for AI Document Intelligence System
-- Compatible with PostgreSQL 15+ and pgvector extension

CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS "vector";

CREATE TABLE IF NOT EXISTS documents (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    filename        VARCHAR(512) NOT NULL,
    stored_path     TEXT NOT NULL,
    file_extension  VARCHAR(16) NOT NULL,
    mime_type       VARCHAR(128) NOT NULL,
    file_size_bytes BIGINT NOT NULL,
    file_sha256     CHAR(64) NOT NULL,
    page_count      INTEGER NOT NULL DEFAULT 0,
    status          VARCHAR(32) NOT NULL DEFAULT 'queued', -- queued | processing | completed | needs_review | failed
    progress_pct    INTEGER NOT NULL DEFAULT 0,
    processing_ms   INTEGER,
    error_message   TEXT,
    uploaded_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    processed_at    TIMESTAMPTZ,
    search_tsv      TSVECTOR
);

CREATE INDEX IF NOT EXISTS idx_documents_sha256 ON documents (file_sha256);
CREATE INDEX IF NOT EXISTS idx_documents_status ON documents (status);
CREATE INDEX IF NOT EXISTS idx_documents_uploaded_at ON documents (uploaded_at DESC);
CREATE INDEX IF NOT EXISTS idx_documents_search_tsv ON documents USING GIN (search_tsv);

CREATE TABLE IF NOT EXISTS document_pages (
    id                BIGSERIAL PRIMARY KEY,
    document_id       UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    page_number       INTEGER NOT NULL,
    sheet_name        VARCHAR(256),
    extraction_method VARCHAR(32) NOT NULL, -- digital_pdf | ocr | spreadsheet | mixed
    raw_text          TEXT NOT NULL DEFAULT '',
    ocr_confidence    REAL,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (document_id, page_number)
);

CREATE INDEX IF NOT EXISTS idx_document_pages_doc ON document_pages (document_id, page_number);

CREATE TABLE IF NOT EXISTS extracted_invoices (
    id                UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    document_id       UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    record_index      INTEGER NOT NULL DEFAULT 0, -- supports multi-invoice PDFs & multi-row spreadsheets
    source_page_start INTEGER,
    source_page_end   INTEGER,
    invoice_number    VARCHAR(128),
    invoice_date      DATE,
    supplier_name     VARCHAR(256),
    customer_name     VARCHAR(256),
    subtotal          NUMERIC(14, 2),
    tax               NUMERIC(14, 2),
    total             NUMERIC(14, 2),
    currency          VARCHAR(16),
    extraction_source VARCHAR(32) NOT NULL DEFAULT 'hybrid_local',
    confidence_json   JSONB NOT NULL DEFAULT '{}'::jsonb,
    raw_ai_json       JSONB NOT NULL DEFAULT '{}'::jsonb,
    needs_review      BOOLEAN NOT NULL DEFAULT FALSE,
    verified_by_human BOOLEAN NOT NULL DEFAULT FALSE,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_extracted_invoices_doc ON extracted_invoices (document_id);
CREATE INDEX IF NOT EXISTS idx_extracted_invoices_inv_num ON extracted_invoices (invoice_number);
CREATE INDEX IF NOT EXISTS idx_extracted_invoices_supplier ON extracted_invoices (supplier_name);
CREATE INDEX IF NOT EXISTS idx_extracted_invoices_needs_review ON extracted_invoices (needs_review);

CREATE TABLE IF NOT EXISTS invoice_line_items (
    id          BIGSERIAL PRIMARY KEY,
    invoice_id  UUID NOT NULL REFERENCES extracted_invoices(id) ON DELETE CASCADE,
    line_index  INTEGER NOT NULL,
    description TEXT,
    quantity    NUMERIC(12, 4),
    unit_price  NUMERIC(14, 4),
    line_total  NUMERIC(14, 2)
);

CREATE INDEX IF NOT EXISTS idx_line_items_invoice ON invoice_line_items (invoice_id);

CREATE TABLE IF NOT EXISTS validation_errors (
    id             BIGSERIAL PRIMARY KEY,
    document_id    UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    invoice_id     UUID REFERENCES extracted_invoices(id) ON DELETE CASCADE,
    rule_code      VARCHAR(64) NOT NULL,
    severity       VARCHAR(16) NOT NULL, -- error | warning | info
    field_name     VARCHAR(64),
    message        TEXT NOT NULL,
    expected_value TEXT,
    actual_value   TEXT,
    resolved       BOOLEAN NOT NULL DEFAULT FALSE,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_validation_errors_doc ON validation_errors (document_id);
CREATE INDEX IF NOT EXISTS idx_validation_errors_resolved ON validation_errors (resolved);

CREATE TABLE IF NOT EXISTS cross_verification_results (
    id                 BIGSERIAL PRIMARY KEY,
    source_document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    target_document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    source_invoice_id  UUID REFERENCES extracted_invoices(id) ON DELETE CASCADE,
    target_invoice_id  UUID REFERENCES extracted_invoices(id) ON DELETE CASCADE,
    verification_type  VARCHAR(32) NOT NULL, -- pdf_pdf | pdf_excel | doc_doc
    match_key          VARCHAR(256) NOT NULL,
    status             VARCHAR(32) NOT NULL, -- matched | mismatch | missing_counterpart
    discrepancies_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_cross_verify_source ON cross_verification_results (source_document_id);
CREATE INDEX IF NOT EXISTS idx_cross_verify_status ON cross_verification_results (status);

CREATE TABLE IF NOT EXISTS processing_history (
    id          BIGSERIAL PRIMARY KEY,
    document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    event_type  VARCHAR(64) NOT NULL, -- uploaded | queued | processing | extracted | validated | corrected | retried | failed
    status      VARCHAR(32) NOT NULL,
    actor       VARCHAR(128) NOT NULL DEFAULT 'system',
    message     TEXT NOT NULL,
    details_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_processing_history_doc ON processing_history (document_id, created_at DESC);

CREATE TABLE IF NOT EXISTS document_embeddings (
    document_id UUID PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
    model_name  VARCHAR(128) NOT NULL,
    embedding   VECTOR(256) NOT NULL,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_document_embeddings_hnsw
    ON document_embeddings USING hnsw (embedding vector_cosine_ops);

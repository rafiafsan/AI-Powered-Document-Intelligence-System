# Database Schema & Search Design

## Entity-Relationship Diagram

```mermaid
erDiagram
    DOCUMENTS ||--o{ DOCUMENT_PAGES : "has pages/sheets"
    DOCUMENTS ||--o{ EXTRACTED_INVOICES : "yields"
    DOCUMENTS ||--o{ VALIDATION_ERRORS : "flags"
    DOCUMENTS ||--o{ PROCESSING_HISTORY : "logs"
    DOCUMENTS ||--o| DOCUMENT_EMBEDDINGS : "indexed by"
    EXTRACTED_INVOICES ||--o{ INVOICE_LINE_ITEMS : "contains"
    EXTRACTED_INVOICES ||--o{ VALIDATION_ERRORS : "triggers"
    DOCUMENTS ||--o{ CROSS_VERIFICATION_RESULTS : "source/target"

    DOCUMENTS {
        string id PK
        string filename
        string file_extension
        string mime_type
        int file_size_bytes
        string file_sha256
        int page_count
        string status
        int progress_pct
        int processing_ms
        text error_message
        datetime uploaded_at
        datetime processed_at
    }

    DOCUMENT_PAGES {
        int id PK
        string document_id FK
        int page_number
        string sheet_name
        string extraction_method
        text raw_text
        float ocr_confidence
    }

    EXTRACTED_INVOICES {
        string id PK
        string document_id FK
        int record_index
        string invoice_number
        string invoice_date
        string supplier_name
        string customer_name
        float subtotal
        float tax
        float total
        string currency
        string extraction_source
        text confidence_json
        bool needs_review
        bool verified_by_human
    }

    INVOICE_LINE_ITEMS {
        int id PK
        string invoice_id FK
        int line_index
        text description
        float quantity
        float unit_price
        float line_total
    }

    VALIDATION_ERRORS {
        int id PK
        string document_id FK
        string invoice_id FK
        string rule_code
        string severity
        string field_name
        text message
        text expected_value
        text actual_value
        bool resolved
    }

    CROSS_VERIFICATION_RESULTS {
        int id PK
        string source_document_id FK
        string target_document_id FK
        string verification_type
        string match_key
        string status
        text discrepancies_json
    }

    PROCESSING_HISTORY {
        int id PK
        string document_id FK
        string event_type
        string status
        string actor
        text message
        text details_json
        datetime created_at
    }

    DOCUMENT_EMBEDDINGS {
        string document_id PK
        string model_name
        text vector_json
    }
```

## Search Architecture

1. **Keyword & Attribute Filtering (`mode=keyword`)**:
   - Structured SQL filters on `status`, `file_extension`, `supplier_name`, `needs_review`, and `invoice_date` range (`date_from`..`date_to`).
   - Full-text BM25 ranking via SQLite `FTS5` virtual table `documents_fts` (or PostgreSQL `GIN(search_tsv)` in [schema_postgres.sql](file:///c:/Users/HP%20ZBOOK/Desktop/Docoment%20Analyzer/backend/sql/schema_postgres.sql)) indexing `filename`, `suppliers`, `invoice_numbers`, and extracted `raw_text`.
2. **Semantic Vector Search (`mode=semantic`)**:
   - Generates a normalized 256-dimensional dense vector combining word n-grams (`1,2`) and character subword n-grams (`3,5`) projected through a deterministic orthogonal random matrix (or `pgvector` HNSW index with OpenAI/Gemini embeddings in production).
   - Ranks candidate documents by cosine similarity against `document_embeddings`.
3. **Hybrid Search (`mode=hybrid`, default)**:
   - Blends `0.55 * BM25_score + 0.45 * cosine_similarity` so exact invoice numbers and conceptual queries (`"cloud hosting infrastructure"`) both rank accurately.

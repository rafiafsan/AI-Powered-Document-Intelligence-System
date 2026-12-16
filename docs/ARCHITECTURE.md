# System Architecture — DocuPulse AI Document Intelligence

## High-Level Architecture Diagram

```mermaid
flowchart TB
    User["Finance / Ops User (Browser)"] --> UI["React + TypeScript + Tailwind UI<br/>(Upload, Queue Monitor, Review & Edit, Search, Cross-Verify)"]
    UI -->|"REST API (JSON / Multipart)"| API["FastAPI Gateway & Security Layer<br/>(Upload Validation, Magic-Byte & Size Checks, Optional API Key)"]

    API -->|"Enqueue Job (HTTP 202)"| Queue["Persistent Background Worker Pool<br/>(ThreadPoolExecutor / Optional Redis Queue)"]
    API -->|"Query / Correct / Search"| DB[("SQLite + FTS5 + Embeddings<br/>(Prod: PostgreSQL + tsvector + pgvector)")]
    API -->|"Store Raw Binary"| Storage[("Local / Object File Storage<br/>(UUID-keyed, SHA-256 verified)")]

    Queue -->|"1. Task 1: Parse"| Proc["Document Processing Pipeline"]
    Proc -->|"Digital PDF (1000+ pages streaming)"| PyMuPDF["PyMuPDF (fitz) Text Extractor"]
    Proc -->|"Scanned PDF / JPG / PNG / TIFF"| OCR["OpenCV Preprocess + RapidOCR (ONNX)<br/>(Upscale, Denoise, CLAHE, Deskew, Adaptive Binarize)"]
    Proc -->|"XLSX / XLS / CSV"| Sheet["openpyxl / xlrd / chardet + pandas"]

    Proc -->|"Page/Sheet Texts + Rows"| Extract["Task 2: AI Information Extractor<br/>(OpenAI / Gemini JSON Mode or Hybrid Local NLP+Layout)"]
    Extract -->|"Strict Null-Safe JSON + Line Items"| Validate["Task 3: Validation & Cross-Verification<br/>(Missing Fields, Math Rules, Duplicates, PDF-PDF, PDF-Excel)"]
    Validate -->|"Persist & Index"| Index["Task 5: FTS5 BM25 + 256-D Vector Embeddings"]
    Index --> DB
```

## Processing & Design Decisions

### 1. Handling ~1,000-Page PDFs and High Daily Volume
- **Streaming Page Iteration**: `PyMuPDF` (`fitz`) processes PDF pages sequentially without caching decoded page pixmaps across pages, keeping memory constant even on 1,000-page PDFs.
- **Selective OCR Fallback**: Each page is inspected individually (`len(text) >= 25`). Digital pages extract at ~1,000+ pages/second; only raster/scanned pages pay the rendering + OCR cost.
- **Invoice Boundary Segmentation**: Multi-page PDFs are segmented by invoice-number headers so batch PDF packets yield one `ExtractedInvoice` per invoice while multi-page single invoices stay grouped together.
- **Paginated API & UI**: `GET /api/documents/{id}/pages?page_from=...&limit=...` paginates raw text inspection so opening a 1,000-page PDF in the UI never stalls the browser.

### 2. Poor Image Quality & Multi-Format Robustness
- **OpenCV Preprocessing Pipeline** (`preprocess_image_for_ocr`):
  1. Bicubic upscaling for low-resolution scans (`width < 1200px`).
  2. Non-local means denoising (`fastNlMeansDenoising`).
  3. CLAHE local contrast enhancement for faded thermal receipts and shadowed scans.
  4. `minAreaRect`-based skew estimation and affine deskewing (`0.6°–15°`).
  5. Dual-pass OCR: if primary enhanced image yields `<30` chars or `<0.72` confidence, a secondary Gaussian adaptive-thresholded image is OCR'd and the higher-scoring result wins.
- **Spreadsheet Normalization**: Automatic sheet iteration (`XLSX`, `XLS`), `chardet` encoding detection (`UTF-8`, `UTF-8-BOM`, `CP1252`, `Latin-1`), and `csv.Sniffer` delimiter detection (`,`, `;`, `\t`, `|`).

### 3. Hybrid AI Extraction Without Hallucinations
- Supports `openai` (`gpt-4o-mini`), `gemini` (`gemini-2.5-flash`), and `hybrid_local` (deterministic layout + NLP + tabular header mapper) behind a single structured JSON contract.
- Missing or uncertain fields remain `null` and trigger `MISSING_REQUIRED_FIELD` or `LOW_EXTRACTION_CONFIDENCE` flags for human review instead of guessing values.

### 4. Financial Validation & Cross-Verification
- **Intra-Document Rules**: Required fields, ISO date validation, negative number checks, tax rate anomaly (`>50%`), line-item multiplication (`qty * unit_price == line_total`), line-item sum (`sum(line_total) == subtotal`), and invoice total (`subtotal + tax == total`) within `±0.02`.
- **Inter-Document Rules**: Exact file SHA-256 duplicate detection, normalized `(invoice_number, supplier_name)` duplicate detection, **PDF-vs-PDF** discrepancy checks, and **PDF-vs-Excel/CSV** reconciliation (`matched`, `mismatch`, `missing_counterpart`).

### 5. Security & Production Scaling
- **Upload Security**: Filename sanitization (`Path.name` + regex whitelist), resolved-path containment check, extension whitelist, configurable size limits (`MAX_UPLOAD_MB`), and executable/HTML signature rejection (`MZ`, ELF, `<script`, `<!DOCTYPE html`).
- **Production Swap**: Local zero-dependency defaults (`SQLite + FTS5 + ThreadPoolExecutor`) swap cleanly via `.env` to `PostgreSQL + pgvector` ([schema_postgres.sql](file:///c:/Users/HP%20ZBOOK/Desktop/Docoment%20Analyzer/backend/sql/schema_postgres.sql)) and `Redis` for horizontal multi-node worker scaling.

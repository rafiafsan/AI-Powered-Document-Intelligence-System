# DocuPulse AI — Financial Document Intelligence System

An end-to-end AI-powered document processing, OCR, structured information extraction, validation, cross-verification (`PDF ↔ PDF` and `PDF ↔ Excel/CSV`), semantic search, and human-in-the-loop review platform designed to handle high-volume financial documents including **~1,000-page PDFs**.

---

## Features & Architecture

- **Task 1 — Multi-Format Document Processing (`backend/app/services/document_processor.py`)**:
  - **Digital & Large PDFs**: Streams PDFs page-by-page via `PyMuPDF` (`fitz`), handling 1,000+ page documents in seconds without memory bloat. Automatically detects image-only/scanned pages (`<25` chars) and routes them to OCR.
  - **Scanned PDFs & Images (`JPG`, `PNG`, `TIFF` multi-page)**: OpenCV preprocessing pipeline (bicubic upscaling, non-local means denoising, CLAHE contrast enhancement, `minAreaRect` affine deskewing, and adaptive thresholding fallback) + `RapidOCR` (`ONNXRuntime`) with visual line reconstruction.
  - **Spreadsheets (`XLSX`, `XLS`, `CSV`)**: Multi-sheet parsing via `openpyxl` (`read_only=True`) and `xlrd`, plus `chardet` encoding detection and `csv.Sniffer` delimiter detection.
  - **Resilient Error Handling**: Gracefully catches corrupted, encrypted, truncated, or empty files without crashing workers.
- **Task 2 — AI Information Extraction (`backend/app/services/ai_extractor.py`)**:
  - Extracts `invoice_number`, `invoice_date`, `supplier_name`, `customer_name`, `subtotal`, `tax`, `total`, `currency`, and `line_items` with per-field confidence scores.
  - Supports **OpenAI** (`gpt-4o-mini`), **Gemini** (`gemini-2.5-flash`), and an offline deterministic **Hybrid Local** layout + NLP + tabular extractor.
  - Strictly returns `null` for missing or uncertain fields without hallucinating values.
- **Task 3 — Validation & Cross-Verification (`backend/app/services/validator.py`)**:
  - Flags missing required fields, negative/invalid numeric values, invalid/future dates, tax anomalies, line-item math mismatches, subtotal+tax!=total mismatches, low-confidence fields, duplicate file hashes, and duplicate invoices.
  - Runs **PDF-vs-PDF** and **PDF-vs-Excel/CSV** cross-verification (`matched`, `mismatch`, `missing_counterpart`) with field-level discrepancy diffs.
- **Task 4 — REST API & Background Processing (`backend/app/routers/`, `worker_queue.py`)**:
  - Multi-file upload (`POST /api/documents/upload`), status polling, paginated page inspection (`GET /api/documents/{id}/pages`), manual correction + audit log + auto re-validation (`PATCH /api/documents/{id}/invoices/{invoice_id}`), and failed-job reprocessing (`POST /api/documents/{id}/reprocess`, `POST /api/documents/reprocess-failed`).
  - Persistent background `ThreadPoolExecutor` worker queue with startup recovery (and optional Redis configuration via `.env`).
- **Task 5 — Database & Hybrid Search (`backend/app/database.py`, `search_engine.py`)**:
  - Stores documents, pages, extracted invoices, line items, validation errors, cross-verification matches, processing history, FTS5 full-text index, and 256-d dense embeddings.
  - Supports **Keyword** (`SQLite FTS5 BM25`), **Semantic** (`cosine similarity`), and **Hybrid** search with structured attribute filters.
  - Production **PostgreSQL + pgvector + tsvector** schema provided in [schema_postgres.sql](file:///c:/Users/HP%20ZBOOK/Desktop/Docoment%20Analyzer/backend/sql/schema_postgres.sql).
- **Task 6 — React + TypeScript UI (`frontend/`)**:
  - Drag-and-drop multi-file upload, live progress queue, document inspector with editable invoice fields & line items, paginated raw text/OCR viewer, audit history, keyword/semantic search tab, and cross-verification tab.

---

## Project Structure

```text
Docoment Analyzer/
├── backend/
│   ├── app/
│   │   ├── main.py                  # FastAPI entrypoint
│   │   ├── config.py                # Settings & env config
│   │   ├── database.py              # SQLAlchemy ORM + SQLite FTS5
│   │   ├── schemas.py               # Pydantic v2 API schemas
│   │   ├── routers/                 # documents, search, cross_verify, stats
│   │   └── services/                # document_processor, ai_extractor, validator, search_engine, worker_queue, security
│   ├── scripts/
│   │   ├── generate_sample_dataset.py
│   │   └── run_evaluation.py
│   ├── sql/schema_postgres.sql      # Production PostgreSQL + pgvector schema
│   ├── tests/                       # Automated pytest suite
│   └── requirements.txt
├── frontend/                        # React + TypeScript + Vite + Tailwind CSS
├── docs/
│   ├── ARCHITECTURE.md              # Architecture diagram & design decisions
│   ├── DATABASE_SCHEMA.md           # ER diagram & search design
│   ├── EVALUATION_REPORT.md         # Measured accuracy, latency & reliability metrics
│   ├── AI_PROMPTS_AND_DISCLOSURE.md # AI extraction prompts & disclosure
│   └── WALKTHROUGH.md               # Live demo walkthrough guide
└── .env.example
```

---

## Setup & Running Locally

### Prerequisites
- Python 3.11+
- Node.js 20+ & npm

### 1. Backend Setup
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# Start FastAPI server
uvicorn app.main:app --host 127.0.0.1 --port 8000
```
API docs will be available at `http://127.0.0.1:8000/docs`.

### 2. Frontend Setup
```powershell
cd frontend
npm install
npm run dev
```
Open `http://localhost:5173`.

### 3. Optional Environment Variables (`.env`)
Copy `.env.example` to `.env` to enable OpenAI/Gemini LLM extraction, PostgreSQL + pgvector, or API key authentication:
```env
LLM_PROVIDER=hybrid_local   # hybrid_local | openai | gemini
OPENAI_API_KEY=
GEMINI_API_KEY=
DATABASE_URL=sqlite:///./data/docupulse.db
```

---

## Running Automated Tests & Evaluation Benchmark

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -v
.\.venv\Scripts\python.exe scripts\run_evaluation.py
```

See [EVALUATION_REPORT.md](file:///c:/Users/HP%20ZBOOK/Desktop/Docoment%20Analyzer/docs/EVALUATION_REPORT.md) for measured extraction accuracy, 1,000-page PDF throughput, and failure handling metrics.

# 60-Document Collected Corpus & Live System Test Report

All 60 documents were generated into [collected_documents](file:///c:/Users/HP%20ZBOOK/Desktop/Docoment%20Analyzer/collected_documents) via [collect_and_test_60.py](file:///c:/Users/HP%20ZBOOK/Desktop/Docoment%20Analyzer/backend/scripts/collect_and_test_60.py) and tested end-to-end against the live FastAPI server running on `http://127.0.0.1:8000` (with results visible in the live React UI on `http://localhost:5173`).

---

## 1. Collected Corpus Composition (`collected_documents/`)

| Folder | Format / Scenario | Files | Pages / Sheets |
|---|---|---:|---:|
| `01_pdf_digital/` | Digital PDFs (clean, multi-page, 1,000-page PDF, missing fields, math mismatch, duplicate, 3-invoice batch PDF) | 20 | 1,026 |
| `02_pdf_scanned_ocr/` | Raster-only scanned PDFs (7 clean, 3 noisy/degraded) | 10 | 10 |
| `03_images_ocr/` | 4 PNGs, 5 skewed/noisy JPGs (`±2.4°`–`±2.8°`), 3 multi-page TIFFs | 12 | 15 |
| `04_spreadsheets_xlsx_csv/` | 7 multi-sheet XLSX workbooks + 7 CSV files (comma, `;`, `\t`, UTF-8, UTF-8-BOM, Latin-1) | 14 | 21 |
| `05_corrupted_edge_cases/` | Corrupted PDF, truncated JPG, invalid ZIP XLSX, 0-byte CSV | 4 | 0 |
| **Total** | | **60** | **1,071** |

---

## 2. Live End-to-End Processing Summary

- **Batch Upload & Processing Wall-Clock Time (60 files, 4 concurrent workers)**: **146.9 s**
- **Total Pages & Sheets Processed**: **1,071**
- **Total Invoices Extracted**: **65** (from the 60-file corpus, after skipping non-invoice `"Notes"` tabs in multi-sheet XLSX workbooks)
- **Valid Document Processing Success Rate (`56 / 56`)**: **100.0%**
- **Corrupted File Error Capture Rate (`4 / 4`)**: **100.0%**
- **Final Corpus Status Breakdown (after automated manual-correction test & XLSX reprocessing)**:
  - `completed`: **53** (includes `dig_18_math_mismatch.pdf` resolved via `PATCH` correction test and `xl_02`–`xl_07`)
  - `needs_review`: **3** (`dig_17_missing_fields.pdf`, `dig_19_duplicate_inv001.pdf`, `xl_01_ap_cross_verify_ledger.xlsx`)
  - `failed`: **4** (the 4 intentionally corrupted files in `05_corrupted_edge_cases/`)

---

## 3. Measured Extraction Accuracy (`hybrid_local` Mode)

- **Overall Field Accuracy**: **98.88%**
- **Line-Item Detection Rate**: **96.15%**

| Field | Accuracy (%) |
|---|---:|
| `invoice_number` | **100.00%** |
| `invoice_date` | **100.00%** |
| `supplier_name` | **92.86%** |
| `customer_name` | **98.21%** |
| `subtotal` | **100.00%** |
| `tax` | **100.00%** |
| `total` | **100.00%** |
| `currency` | **100.00%** |

---

## 4. Latency & Accuracy by Modality

| Category | Files | Pages / Sheets | Avg Latency (ms) | Max Latency (ms) | Field Accuracy (%) |
|---|---:|---:|---:|---:|---:|
| `pdf_digital` | 15 | 19 | 680.1 ms | 1,003 ms | 100.00% |
| `pdf_digital_1000p` | 1 | 1,000 | **8,756.0 ms** | **8,756 ms** | **100.00%** |
| `pdf_digital_batch` (3 invoices) | 1 | 3 | 1,894.0 ms | 1,894 ms | 100.00% |
| `pdf_scanned_ocr` | 10 | 10 | 27,741.5 ms | 35,105 ms | 96.25% |
| `image_ocr` (PNG & skewed JPG) | 9 | 9 | 19,194.1 ms | 23,750 ms | 97.22% |
| `image_tiff_ocr` (multi-page) | 3 | 6 | 26,661.3 ms | 29,600 ms | 100.00% |
| `spreadsheet_xlsx` | 7 | 14 | 563.0 ms | 2,250 ms | 100.00% |
| `spreadsheet_csv` | 7 | 7 | 837.4 ms | 2,034 ms | 100.00% |
| `corrupted` | 4 | 0 | 183.8 ms | 268 ms | N/A (cleanly failed) |

---

## 5. Validation, Cross-Verification, Search & Correction Checks

- **Cross-Verification (`POST /api/cross-verify/run`)**:
  - `pdf_pdf`: **1 mismatch** (`INV-60D-001` duplicate PDF with altered total)
  - `pdf_excel`: **6 matched**, **3 mismatches** (including intentional `$35` discrepancies in `xl_01` `Discrepancy_Queue`), **36 missing_counterpart** (PDF/image invoices not present in the Excel AP ledger)
- **Search (`GET /api/search`)**:
  - Keyword (`INV-60D-001`): **3 hits**
  - Semantic (`kubernetes cloud storage`): **16 hits**
  - Hybrid (`Nordic Logistics`): **5 hits**
- **Manual Correction & Reprocessing**:
  - `PATCH /api/documents/{id}/invoices/{inv_id}` on `dig_18_math_mismatch.pdf` cleared validation errors and transitioned status to `completed`.
  - `POST /api/documents/reprocess-failed` queued and re-ran all **4** failed jobs cleanly.
- **Note on Bug Discovered & Fixed During Batch Test**: Initial multi-sheet XLSX testing flagged auxiliary `"Notes"` tabs as blank invoices (`MISSING_REQUIRED_FIELD`). Updated `_extract_from_spreadsheet()` in [ai_extractor.py](file:///c:/Users/HP%20ZBOOK/Desktop/Docoment%20Analyzer/backend/app/services/ai_extractor.py), re-ran `pytest` (**9/9 passed in 38.91s**), and reprocessed `xl_02`–`xl_07` on the live server, resolving all 6 to `completed` with `0` errors.

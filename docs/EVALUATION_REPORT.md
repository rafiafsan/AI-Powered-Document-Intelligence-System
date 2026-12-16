# Evaluation Report — Labeled Dataset Benchmark (Deliverable 7)

All metrics below were measured directly by executing [run_evaluation.py](file:///c:/Users/HP%20ZBOOK/Desktop/Docoment%20Analyzer/backend/scripts/run_evaluation.py) against the complete document processing + extraction pipeline (`hybrid_local` mode, RapidOCR + OpenCV preprocessing + PyMuPDF + openpyxl/pandas) and saved to [evaluation_metrics.json](file:///c:/Users/HP%20ZBOOK/Desktop/Docoment%20Analyzer/backend/data/evaluation_metrics.json).

---

## 1. Dataset Composition (22 Labeled Documents)

| Category | Count | Total Pages / Sheets | Description |
|---|---:|---:|---|
| Digital PDFs | 4 | 6 | Clean single-page, multi-page (`3` pages), multi-currency (`EUR`), and missing-field invoice (`null` tax & invoice_number) |
| Large Digital PDF (1,000 pages) | 1 | 1,000 | 1,000-page digital PDF invoice + 999 appendix pages |
| Scanned PDFs (OCR) | 4 | 4 | Raster-only PDFs (including degraded/noisy scan) routed through OpenCV + RapidOCR |
| Images (OCR) | 5 | 6 | Clean `PNG`, noisy/blurred/skewed `JPG` (`3.2°` and `-2.1°` rotation), and 2-page `TIFF` |
| Spreadsheets (`XLSX`, `CSV`) | 4 | 4 | Multi-column `XLSX` workbooks, comma `CSV`, and `;`-delimited `Latin-1` `CSV` |
| Corrupted Failure Scenarios | 4 | 0 | Malformed PDF stream, truncated JPEG, invalid ZIP XLSX, and 0-byte CSV |
| **Total** | **22** | **1,020** | |

---

## 2. Success Rate & Failure Rate

| Metric | Measured Result |
|---|---:|
| Valid Document Processing Success Rate (`18 / 18`) | **100.00%** |
| Corrupted Document Clean Error Capture Rate (`4 / 4`) | **100.00%** |
| Unexpected Failure Rate on Valid Documents (`0 / 18`) | **0.00%** |
| Overall Corpus Completed vs Expected-Failed (`18 / 22` vs `4 / 22`) | **81.82% / 18.18%** |

---

## 3. Extraction Accuracy (Measured Against Ground-Truth JSON)

- **Overall Field Extraction Accuracy**: **97.92%**
- **Line-Item Detection Rate**: **100.00%**

| Field | Accuracy (%) | Notes |
|---|---:|---|
| `invoice_number` | **100.00%** | Includes strict `null` preservation on `dig_04_missing.pdf` |
| `invoice_date` | **100.00%** | ISO `YYYY-MM-DD` normalization |
| `supplier_name` | **83.33%** | 3 noisy/skewed OCR samples merged CamelCase spacing (`SilverlineTelecom`, `RedwoodSecurity`, `SummitHardware`) |
| `customer_name` | **100.00%** | |
| `subtotal` | **100.00%** | Within `±0.02` |
| `tax` | **100.00%** | Includes strict `null` preservation when absent |
| `total` | **100.00%** | |
| `currency` | **100.00%** | `USD` and `EUR` |

---

## 4. Processing Time & Throughput by Modality

| Category | Docs | Pages / Sheets | Avg Time (ms) | Max Time (ms) | Field Accuracy (%) |
|---|---:|---:|---:|---:|---:|
| `digital_pdf` | 4 | 6 | 34.99 ms | 59.56 ms | 100.00% |
| `digital_pdf_1000p` | 1 | 1,000 | **1,393.13 ms** | **1,393.13 ms** | **100.00%** |
| `scanned_pdf_ocr` | 4 | 4 | 7,454.33 ms | 8,397.07 ms | 96.88% |
| `image_ocr` | 5 | 6 | 5,256.34 ms | 7,803.35 ms | 95.00% |
| `spreadsheet` | 4 | 4 | 93.72 ms | 254.86 ms | 100.00% |
| `corrupted` | 4 | 0 | 0.97 ms | 1.90 ms | N/A (cleanly failed) |

### Key Takeaways
1. **1,000-Page PDF Scalability**: Streaming text extraction + head/tail summary extraction processed a 1,000-page PDF in **1.39 seconds (~718 pages/sec)** with **100% extraction accuracy**.
2. **Degraded Image Resilience**: OpenCV upscaling, denoising, CLAHE contrast enhancement, affine deskewing, and adaptive thresholding fallback enabled **95.0%–96.88% field accuracy** and **100% line-item detection** across skewed and noisy scans.
3. **Failure Isolation**: Corrupted files fail fast in **<1 ms** average without affecting concurrent worker threads.

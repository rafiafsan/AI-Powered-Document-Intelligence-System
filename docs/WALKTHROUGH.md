# Walkthrough & Demo Guide (Deliverable 8)

Use this step-by-step script to record a 3–5 minute walkthrough of the live DocuPulse AI application.

## 1. Start the Application
Terminal 1 (Backend):
```powershell
cd "c:\Users\HP ZBOOK\Desktop\Docoment Analyzer\backend"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Terminal 2 (Frontend):
```powershell
cd "c:\Users\HP ZBOOK\Desktop\Docoment Analyzer\frontend"
npm run dev
```

Generate the ready-to-upload sample pack (including a 1,000-page PDF, scanned PDF, skewed JPG, multi-page TIFF, Excel ledger, CSV, and corrupted file):
```powershell
cd "c:\Users\HP ZBOOK\Desktop\Docoment Analyzer\backend"
.\.venv\Scripts\python.exe scripts\generate_sample_dataset.py
```

Open `http://localhost:5173` in your browser.

---

## 2. Demo Script
1. **Multi-File Upload & Background Queue (`Upload & Processing Queue` tab)**:
   - Drag and drop all 9 files from `backend/data/sample_dataset/` into the upload dropzone.
   - Show live progress bars updating automatically (`queued` → `processing` → `completed` / `needs_review` / `failed`), including the 1,000-page PDF (`03_enterprise_1000pages.pdf`) completing rapidly.
2. **Inspect Extracted JSON & Validation Errors**:
   - Click `02_nova_freight_mismatch.pdf` (`Needs Review`).
   - Show the `SUBTOTAL_TAX_TOTAL_MISMATCH` alert (`800 + 80 = 880 != 925`).
   - Edit **Total** from `925` to `880`, enter a note `"Verified against PO"`, and click **Save & Re-Validate**.
   - Show the status turning green (`Completed`) and inspect the **Audit History** tab to confirm the correction trail.
3. **Raw Text / OCR & Paginated 1,000-Page Inspection**:
   - Click `03_enterprise_1000pages.pdf` → open **Raw Text / OCR (1000)** → paginate through pages cleanly.
   - Click `05_skewed_noisy_scan.jpg` → show OCR extraction confidence and reconstructed text from the skewed, noisy scan.
4. **PDF–PDF & PDF–Excel Cross-Verification (`Cross-Verification` tab)**:
   - Click **Run Cross-Verification**.
   - Show `INV-2026-101` (`Apex Cloud Ltd`) and `INV-2026-103` (`Nordic Supply GmbH`) marked `Matched` between PDF and `07_finance_ledger.xlsx`, and show `missing_counterpart` or `mismatch` alerts where records differ.
5. **Keyword & Semantic Search (`Keyword & Semantic Search` tab)**:
   - Search `"Kubernetes"` in **Keyword (FTS5 BM25)** mode.
   - Search `"cloud cluster infrastructure"` in **Semantic (Vector Cosine)** mode and apply `File Type = PDF` filter.
6. **Failed Job Reprocessing**:
   - Point out `09_corrupted_sample.pdf` marked `Failed` with a clean diagnostic error (`Corrupted or unreadable PDF`), then click **Retry Failed** in the top bar to demonstrate resilient recovery.

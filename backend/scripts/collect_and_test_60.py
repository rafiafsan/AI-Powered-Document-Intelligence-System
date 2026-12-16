from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

import httpx

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from tests.helpers_dataset import (
    create_csv_file,
    create_digital_invoice_pdf,
    create_invoice_image_file,
    create_multi_invoice_pdf,
    create_multipage_tiff,
    create_multisheet_xlsx,
    create_scanned_pdf,
)

COLLECTED_DIR = PROJECT_ROOT / "collected_documents"
API_BASE = "http://127.0.0.1:8000"

SUPPLIERS = [
    "Apex Cloud Ltd",
    "Nordic Logistics GmbH",
    "Vertex Analytics Inc",
    "Beacon Freight Corp",
    "Summit Packaging Co",
    "Horizon Energy Partners",
    "BlueSky Hosting LLC",
    "Redwood Security Systems",
    "Pacific Courier Express",
    "EuroParts Manufacturing",
    "Delta Robotics Ltd",
    "Atlas Industrial Supply",
]
CUSTOMERS = [
    "Global Retail Corp",
    "Meridian Holdings",
    "FinCorp International",
    "Acorn Enterprises",
]
CURRENCIES = ["USD", "EUR", "GBP", "CAD", "AUD"]
ITEM_DESCS = [
    "Managed Kubernetes Cluster",
    "International Freight Pallet",
    "Enterprise Security Audit",
    "Industrial Packaging Cartons",
    "Cloud Storage & Backup",
    "Telemetry Hardware Sensors",
    "API Gateway Enterprise Tier",
    "Quarterly Support Retainer",
]


def _norm_str(v: Any) -> str:
    if v is None:
        return ""
    return " ".join(str(v).strip().lower().split())


def _field_match(field: str, pred: Any, truth: Any) -> bool:
    if truth is None:
        return pred is None
    if pred is None:
        return False
    if field in ("subtotal", "tax", "total"):
        return abs(float(pred) - float(truth)) <= 0.02
    if field in ("supplier_name", "customer_name"):
        ps, ts = _norm_str(pred), _norm_str(truth)
        return ps == ts or ts in ps or ps in ts
    if field == "invoice_number":
        return _norm_str(pred).replace("-", "") == _norm_str(truth).replace("-", "")
    return _norm_str(pred) == _norm_str(truth)


def generate_60_documents() -> List[Dict[str, Any]]:
    if COLLECTED_DIR.exists():
        for p in sorted(COLLECTED_DIR.rglob("*"), reverse=True):
            if p.is_file():
                p.unlink()

    dir_dig = COLLECTED_DIR / "01_pdf_digital"
    dir_scan = COLLECTED_DIR / "02_pdf_scanned_ocr"
    dir_img = COLLECTED_DIR / "03_images_ocr"
    dir_xl = COLLECTED_DIR / "04_spreadsheets_xlsx_csv"
    dir_bad = COLLECTED_DIR / "05_corrupted_edge_cases"
    for d in (dir_dig, dir_scan, dir_img, dir_xl, dir_bad):
        d.mkdir(parents=True, exist_ok=True)

    manifest: List[Dict[str, Any]] = []
    ledger_rows_matched: List[List[Any]] = []
    ledger_rows_mismatch: List[List[Any]] = []

    # 1. 20 Digital PDFs (clean, multi-page, multi-invoice, 1000-page, missing fields, math errors, duplicate)
    for i in range(1, 21):
        inv_num = f"INV-60D-{i:03d}"
        sup = SUPPLIERS[(i - 1) % len(SUPPLIERS)]
        cust = CUSTOMERS[(i - 1) % len(CUSTOMERS)]
        cur = CURRENCIES[(i - 1) % len(CURRENCIES)]
        dt = f"2026-10-{(i % 28) + 1:02d}"
        qty = (i % 4) + 1
        unit_p = round(120.0 + i * 25.5, 2)
        sub = round(qty * unit_p, 2)
        tax = round(sub * 0.10, 2)
        tot = round(sub + tax, 2)
        desc = ITEM_DESCS[(i - 1) % len(ITEM_DESCS)]
        items = [{"description": desc, "quantity": qty, "unit_price": unit_p, "line_total": sub}]

        if i == 16:
            # 1,000-page digital PDF
            fpath = dir_dig / f"dig_{i:02d}_1000pages.pdf"
            create_digital_invoice_pdf(fpath, inv_num, dt, sup, cust, items, sub, tax, tot, cur, extra_filler_pages=999)
            cat = "pdf_digital_1000p"
            expected_status = "completed"
        elif i == 17:
            # Missing invoice number & tax (should return null and flag needs_review)
            fpath = dir_dig / f"dig_{i:02d}_missing_fields.pdf"
            inv_num_actual = None
            tax_actual = None
            create_digital_invoice_pdf(fpath, None, dt, sup, cust, items, sub, None, sub, cur)
            cat = "pdf_digital_missing"
            expected_status = "needs_review"
            inv_num = None
            tax = None
            tot = sub
        elif i == 18:
            # Intentional arithmetic mismatch (subtotal + tax != total)
            fpath = dir_dig / f"dig_{i:02d}_math_mismatch.pdf"
            tot = round(sub + tax + 45.0, 2)
            create_digital_invoice_pdf(fpath, inv_num, dt, sup, cust, items, sub, tax, tot, cur)
            cat = "pdf_digital_mismatch"
            expected_status = "needs_review"
        elif i == 19:
            # Duplicate of INV-60D-001 with differing total -> triggers DUPLICATE_INVOICE & pdf_pdf mismatch
            fpath = dir_dig / f"dig_{i:02d}_duplicate_inv001.pdf"
            inv_num = "INV-60D-001"
            sup = SUPPLIERS[0]
            cust = CUSTOMERS[0]
            cur = CURRENCIES[0]
            dt = "2026-10-02"
            sub = 145.50
            tax = 14.55
            tot = 185.05  # differs from doc 1 total (160.05) while subtotal+tax=160.05 -> also triggers math check
            items = [{"description": ITEM_DESCS[0], "quantity": 1, "unit_price": 145.50, "line_total": 145.50}]
            create_digital_invoice_pdf(fpath, inv_num, dt, sup, cust, items, sub, tax, tot, cur)
            cat = "pdf_digital_duplicate"
            expected_status = "needs_review"
        elif i == 20:
            # Multi-invoice batch PDF containing 3 invoices in one file
            fpath = dir_dig / f"dig_{i:02d}_multi_invoice_batch.pdf"
            create_multi_invoice_pdf(
                fpath,
                [
                    {
                        "invoice_number": "INV-BATCH-901",
                        "invoice_date": "2026-11-01",
                        "supplier_name": "Apex Cloud Ltd",
                        "customer_name": "Global Retail Corp",
                        "subtotal": 200.0,
                        "tax": 20.0,
                        "total": 220.0,
                        "line_items": [{"description": "Node A", "quantity": 2, "unit_price": 100.0, "line_total": 200.0}],
                    },
                    {
                        "invoice_number": "INV-BATCH-902",
                        "invoice_date": "2026-11-02",
                        "supplier_name": "Nordic Logistics GmbH",
                        "customer_name": "Global Retail Corp",
                        "subtotal": 300.0,
                        "tax": 30.0,
                        "total": 330.0,
                        "line_items": [{"description": "Freight B", "quantity": 1, "unit_price": 300.0, "line_total": 300.0}],
                    },
                    {
                        "invoice_number": "INV-BATCH-903",
                        "invoice_date": "2026-11-03",
                        "supplier_name": "Vertex Analytics Inc",
                        "customer_name": "Global Retail Corp",
                        "subtotal": 400.0,
                        "tax": 40.0,
                        "total": 440.0,
                        "line_items": [{"description": "License C", "quantity": 4, "unit_price": 100.0, "line_total": 400.0}],
                    },
                ],
            )
            manifest.append({
                "path": fpath,
                "category": "pdf_digital_batch",
                "expected_status": "completed",
                "expected_records": 3,
                "truth": {
                    "invoice_number": "INV-BATCH-901",
                    "invoice_date": "2026-11-01",
                    "supplier_name": "Apex Cloud Ltd",
                    "customer_name": "Global Retail Corp",
                    "subtotal": 200.0,
                    "tax": 20.0,
                    "total": 220.0,
                    "currency": "USD",
                    "line_item_count": 1,
                },
            })
            continue
        else:
            extra_pages = 2 if i in (5, 10) else 0
            fpath = dir_dig / f"dig_{i:02d}_{sup.split()[0].lower()}.pdf"
            create_digital_invoice_pdf(fpath, inv_num, dt, sup, cust, items, sub, tax, tot, cur, extra_filler_pages=extra_pages)
            cat = "pdf_digital"
            expected_status = "completed"
            if i <= 6:
                ledger_rows_matched.append([inv_num, dt, sup, cust, sub, tax, tot, cur])
            elif i in (7, 8):
                # Deliberate ledger discrepancy for PDF-Excel cross verification
                ledger_rows_mismatch.append([inv_num, dt, sup, cust, sub, tax, round(tot + 35.0, 2), cur])

        manifest.append({
            "path": fpath,
            "category": cat,
            "expected_status": expected_status,
            "expected_records": 1,
            "truth": {
                "invoice_number": inv_num,
                "invoice_date": dt,
                "supplier_name": sup,
                "customer_name": cust,
                "subtotal": sub,
                "tax": tax,
                "total": tot,
                "currency": cur,
                "line_item_count": 1,
            },
        })

    # 2. 10 Scanned PDFs (OCR)
    for i in range(1, 11):
        inv_num = f"INV-SCN-{i:03d}"
        sup = SUPPLIERS[(i + 2) % len(SUPPLIERS)]
        cust = CUSTOMERS[(i + 1) % len(CUSTOMERS)]
        dt = f"2026-09-{(i % 25) + 1:02d}"
        sub = round(250.0 + i * 35.0, 2)
        tax = round(sub * 0.10, 2)
        tot = round(sub + tax, 2)
        degrade = i in (3, 7, 9)
        fpath = dir_scan / f"scan_{i:02d}_{'degraded' if degrade else 'clean'}.pdf"
        lines = [
            "INVOICE",
            f"Supplier: {sup}",
            f"Bill To: {cust}",
            f"Invoice Number: {inv_num}",
            f"Invoice Date: {dt}",
            "Currency: USD",
            f"Managed Service   1   {sub:.2f}   {sub:.2f}",
            f"Subtotal: ${sub:.2f}",
            f"Tax: ${tax:.2f}",
            f"Total: ${tot:.2f}",
        ]
        create_scanned_pdf(fpath, lines, degrade=degrade)
        manifest.append({
            "path": fpath,
            "category": "pdf_scanned_ocr",
            "expected_status": "completed",
            "expected_records": 1,
            "truth": {
                "invoice_number": inv_num,
                "invoice_date": dt,
                "supplier_name": sup,
                "customer_name": cust,
                "subtotal": sub,
                "tax": tax,
                "total": tot,
                "currency": "USD",
                "line_item_count": 1,
            },
        })

    # 3. 12 Image Documents (4 PNG, 5 skewed/noisy JPG, 3 multi-page TIFF)
    for i in range(1, 10):
        ext = ".png" if i <= 4 else ".jpg"
        inv_num = f"INV-IMG-{i:03d}"
        sup = SUPPLIERS[(i + 4) % len(SUPPLIERS)]
        cust = CUSTOMERS[i % len(CUSTOMERS)]
        dt = f"2026-08-{(i % 25) + 1:02d}"
        sub = round(300.0 + i * 40.0, 2)
        tax = round(sub * 0.10, 2)
        tot = round(sub + tax, 2)
        degrade = i > 4
        skew = (2.8 if i % 2 == 0 else -2.4) if i > 4 else 0.0
        fpath = dir_img / f"img_{i:02d}_{'skew_noisy' if degrade else 'clean'}{ext}"
        create_invoice_image_file(
            fpath,
            invoice_number=inv_num,
            invoice_date=dt,
            supplier=sup,
            customer=cust,
            items=[{"description": "Hardware Units", "quantity": 2, "unit_price": round(sub / 2, 2), "line_total": sub}],
            subtotal=sub,
            tax=tax,
            total=tot,
            degrade=degrade,
            skew_deg=skew,
        )
        manifest.append({
            "path": fpath,
            "category": "image_ocr",
            "expected_status": "completed",
            "expected_records": 1,
            "truth": {
                "invoice_number": inv_num,
                "invoice_date": dt,
                "supplier_name": sup,
                "customer_name": cust,
                "subtotal": sub,
                "tax": tax,
                "total": tot,
                "currency": "USD",
                "line_item_count": 1,
            },
        })

    for i in range(1, 4):
        inv_num = f"INV-TIF-{i:03d}"
        sup = SUPPLIERS[(i + 6) % len(SUPPLIERS)]
        cust = CUSTOMERS[i % len(CUSTOMERS)]
        dt = f"2026-08-1{i}"
        sub = round(400.0 + i * 50.0, 2)
        tax = round(sub * 0.10, 2)
        tot = round(sub + tax, 2)
        fpath = dir_img / f"img_{9+i:02d}_multipage.tiff"
        create_multipage_tiff(
            fpath,
            [
                [
                    "INVOICE",
                    f"Supplier: {sup}",
                    f"Bill To: {cust}",
                    f"Invoice Number: {inv_num}",
                    f"Invoice Date: {dt}",
                    "Currency: USD",
                    f"Subtotal: ${sub:.2f}",
                    f"Tax: ${tax:.2f}",
                    f"Total: ${tot:.2f}",
                ],
                [
                    "INVOICE",
                    f"Supplier: {sup}",
                    f"Invoice Number: {inv_num}",
                    "Supporting Delivery Receipt Page 2",
                ],
            ],
        )
        manifest.append({
            "path": fpath,
            "category": "image_tiff_ocr",
            "expected_status": "completed",
            "expected_records": 1,
            "truth": {
                "invoice_number": inv_num,
                "invoice_date": dt,
                "supplier_name": sup,
                "customer_name": cust,
                "subtotal": sub,
                "tax": tax,
                "total": tot,
                "currency": "USD",
                "line_item_count": 0,
            },
        })

    # 4. 14 Spreadsheets (7 XLSX + 7 CSV)
    headers = ["Invoice Number", "Invoice Date", "Supplier", "Customer", "Subtotal", "Tax", "Total", "Currency"]
    # First XLSX holds matched + mismatched rows for PDF-Excel cross verification
    fpath_xl1 = dir_xl / "xl_01_ap_cross_verify_ledger.xlsx"
    create_multisheet_xlsx(
        fpath_xl1,
        {
            "Matched_Invoices": [headers] + ledger_rows_matched,
            "Discrepancy_Queue": [headers] + ledger_rows_mismatch,
        },
    )
    manifest.append({
        "path": fpath_xl1,
        "category": "spreadsheet_xlsx",
        "expected_status": "completed",
        "expected_records": len(ledger_rows_matched) + len(ledger_rows_mismatch),
        "truth": {
            "invoice_number": ledger_rows_matched[0][0],
            "invoice_date": ledger_rows_matched[0][1],
            "supplier_name": ledger_rows_matched[0][2],
            "customer_name": ledger_rows_matched[0][3],
            "subtotal": ledger_rows_matched[0][4],
            "tax": ledger_rows_matched[0][5],
            "total": ledger_rows_matched[0][6],
            "currency": ledger_rows_matched[0][7],
            "line_item_count": 0,
        },
    })

    for i in range(2, 8):
        inv_num = f"INV-XLS-{i:03d}"
        sup = SUPPLIERS[(i + 1) % len(SUPPLIERS)]
        cust = CUSTOMERS[i % len(CUSTOMERS)]
        cur = CURRENCIES[i % len(CURRENCIES)]
        dt = f"2026-11-{(i % 25) + 1:02d}"
        sub = round(500.0 + i * 75.0, 2)
        tax = round(sub * 0.10, 2)
        tot = round(sub + tax, 2)
        fpath = dir_xl / f"xl_{i:02d}_multisheet.xlsx"
        create_multisheet_xlsx(
            fpath,
            {
                "Invoices": [
                    ["Invoice Number", "Invoice Date", "Supplier", "Customer", "Description", "Quantity", "Unit Price", "Line Total", "Subtotal", "Tax", "Total", "Currency"],
                    [inv_num, dt, sup, cust, ITEM_DESCS[i % len(ITEM_DESCS)], 1, sub, sub, sub, tax, tot, cur],
                ],
                "Notes": [["Info"], ["Exported from ERP"]],
            },
        )
        manifest.append({
            "path": fpath,
            "category": "spreadsheet_xlsx",
            "expected_status": "completed",
            "expected_records": 1,
            "truth": {
                "invoice_number": inv_num,
                "invoice_date": dt,
                "supplier_name": sup,
                "customer_name": cust,
                "subtotal": sub,
                "tax": tax,
                "total": tot,
                "currency": cur,
                "line_item_count": 1,
            },
        })

    for i in range(1, 8):
        inv_num = f"INV-CSV-{i:03d}"
        sup = SUPPLIERS[(i + 3) % len(SUPPLIERS)]
        cust = CUSTOMERS[(i + 2) % len(CUSTOMERS)]
        cur = CURRENCIES[(i + 1) % len(CURRENCIES)]
        dt = f"2026-11-{(i % 25) + 1:02d}"
        sub = round(220.0 + i * 45.0, 2)
        tax = round(sub * 0.15, 2)
        tot = round(sub + tax, 2)
        delim = ";" if i in (2, 5) else ("\t" if i == 6 else ",")
        enc = "latin-1" if i in (2, 5) else ("utf-8-sig" if i == 3 else "utf-8")
        fpath = dir_xl / f"csv_{i:02d}_{'semi' if delim == ';' else ('tsv' if delim == chr(9) else 'std')}.csv"
        create_csv_file(
            fpath,
            ["Invoice_No", "Date", "Vendor", "Customer", "Description", "Qty", "Unit Price", "Line Total", "Subtotal", "Tax", "Total", "Currency"],
            [[inv_num, dt, sup, cust, ITEM_DESCS[i % len(ITEM_DESCS)], 1, sub, sub, sub, tax, tot, cur]],
            delimiter=delim,
            encoding=enc,
        )
        manifest.append({
            "path": fpath,
            "category": "spreadsheet_csv",
            "expected_status": "completed",
            "expected_records": 1,
            "truth": {
                "invoice_number": inv_num,
                "invoice_date": dt,
                "supplier_name": sup,
                "customer_name": cust,
                "subtotal": sub,
                "tax": tax,
                "total": tot,
                "currency": cur,
                "line_item_count": 1,
            },
        })

    # 5. 4 Corrupted Edge Cases (making 60 total)
    bad_specs = [
        ("corrupt_01_bad_pdf.pdf", b"%PDF-1.7\ncorrupt_xref_stream"),
        ("corrupt_02_bad_jpg.jpg", b"\xff\xd8\xff\xe0truncated_jpeg_payload"),
        ("corrupt_03_bad_xlsx.xlsx", b"PK\x03\x04invalid_ooxml_zip"),
        ("corrupt_04_empty_csv.csv", b""),
    ]
    for fname, payload in bad_specs:
        fpath = dir_bad / fname
        fpath.write_bytes(payload)
        manifest.append({
            "path": fpath,
            "category": "corrupted",
            "expected_status": "failed",
            "expected_records": 0,
            "truth": {},
        })

    return manifest


def run_live_60_test(manifest: List[Dict[str, Any]]) -> Dict[str, Any]:
    client = httpx.Client(base_url=API_BASE, timeout=60.0)
    t_start_all = time.perf_counter()

    # Upload in batches of 20
    doc_records: List[Dict[str, Any]] = []
    for batch_start in range(0, len(manifest), 20):
        batch = manifest[batch_start : batch_start + 20]
        files_param = []
        opened = []
        try:
            for item in batch:
                p: Path = item["path"]
                fh = open(p, "rb")
                opened.append(fh)
                files_param.append(("files", (p.name, fh, "application/octet-stream")))
            resp = client.post("/api/documents/upload", files=files_param)
            resp.raise_for_status()
            up_data = resp.json()
            for idx, uploaded in enumerate(up_data["uploaded"]):
                doc_records.append({
                    "id": uploaded["id"],
                    "manifest": batch[idx],
                })
        finally:
            for fh in opened:
                fh.close()

    # Poll until all 60 finish
    pending = {r["id"]: r for r in doc_records}
    deadline = time.time() + 300.0
    while pending and time.time() < deadline:
        for did in list(pending.keys()):
            st = client.get(f"/api/documents/{did}/status").json()
            if st["status"] in ("completed", "needs_review", "failed"):
                pending.pop(did)
        if pending:
            time.sleep(0.5)

    total_wall_s = round(time.perf_counter() - t_start_all, 2)
    assert not pending, f"{len(pending)} documents timed out: {list(pending.keys())}"

    # Inspect all 60 documents & evaluate against ground truth
    fields = ["invoice_number", "invoice_date", "supplier_name", "customer_name", "subtotal", "tax", "total", "currency"]
    field_correct = {f: 0 for f in fields}
    field_total = {f: 0 for f in fields}
    status_counts = {"completed": 0, "needs_review": 0, "failed": 0}
    rule_counts: Dict[str, int] = {}
    cat_stats: Dict[str, Dict[str, Any]] = {}
    total_pages = 0
    total_invoices = 0
    line_item_hits = 0
    line_item_expected = 0

    for rec in doc_records:
        did = rec["id"]
        m = rec["manifest"]
        cat = m["category"]
        detail = client.get(f"/api/documents/{did}").json()

        st = detail["status"]
        status_counts[st] = status_counts.get(st, 0) + 1
        total_pages += detail["page_count"]
        total_invoices += len(detail["invoices"])

        cs = cat_stats.setdefault(
            cat,
            {
                "count": 0,
                "pages": 0,
                "completed": 0,
                "needs_review": 0,
                "failed": 0,
                "latencies_ms": [],
                "field_correct": 0,
                "field_total": 0,
            },
        )
        cs["count"] += 1
        cs["pages"] += detail["page_count"]
        cs[st] = cs.get(st, 0) + 1
        if detail["processing_ms"] is not None:
            cs["latencies_ms"].append(detail["processing_ms"])

        for err in detail["validation_errors"]:
            rc = err["rule_code"]
            rule_counts[rc] = rule_counts.get(rc, 0) + 1

        if m["expected_status"] != "failed" and detail["invoices"]:
            pred = detail["invoices"][0]
            truth = m["truth"]
            for f in fields:
                field_total[f] += 1
                cs["field_total"] += 1
                if _field_match(f, pred.get(f), truth.get(f)):
                    field_correct[f] += 1
                    cs["field_correct"] += 1
            if truth.get("line_item_count", 0) > 0:
                line_item_expected += 1
                if len(pred.get("line_items", [])) >= truth["line_item_count"]:
                    line_item_hits += 1

    # Trigger Cross-Verification across live corpus
    cv_resp = client.post("/api/cross-verify/run")
    cv_resp.raise_for_status()
    cv_all = cv_resp.json()
    cv_summary = {"pdf_pdf": {"matched": 0, "mismatch": 0}, "pdf_excel": {"matched": 0, "mismatch": 0, "missing_counterpart": 0}}
    for item in cv_all:
        vt = item["verification_type"]
        st = item["status"]
        if vt in cv_summary:
            cv_summary[vt][st] = cv_summary[vt].get(st, 0) + 1

    # Test Keyword + Semantic + Hybrid Search
    s_kw = client.get("/api/search", params={"q": "INV-60D-001", "mode": "keyword"}).json()
    s_sem = client.get("/api/search", params={"q": "kubernetes cloud storage", "mode": "semantic"}).json()
    s_hyb = client.get("/api/search", params={"q": "Nordic Logistics", "mode": "hybrid"}).json()

    # Test Manual Correction on dig_18_math_mismatch.pdf (keep clean audit trail)
    mismatch_rec = next((r for r in doc_records if r["manifest"]["category"] == "pdf_digital_mismatch"), None)
    correction_verified = False
    if mismatch_rec:
        d_mis = client.get(f"/api/documents/{mismatch_rec['id']}").json()
        inv = d_mis["invoices"][0]
        truth = mismatch_rec["manifest"]["truth"]
        fixed_total = round((inv["subtotal"] or 0.0) + (inv["tax"] or 0.0), 2)
        patch_resp = client.patch(
            f"/api/documents/{mismatch_rec['id']}/invoices/{inv['id']}",
            json={
                "invoice_number": inv["invoice_number"],
                "invoice_date": inv["invoice_date"],
                "supplier_name": inv["supplier_name"],
                "customer_name": inv["customer_name"],
                "subtotal": inv["subtotal"],
                "tax": inv["tax"],
                "total": fixed_total,
                "currency": inv["currency"],
                "actor": "batch60_qa",
                "comment": "Corrected intentional mismatch during 60-doc live test",
            },
        )
        if patch_resp.status_code == 200:
            after = client.get(f"/api/documents/{mismatch_rec['id']}").json()
            correction_verified = after["status"] == "completed" and len(after["validation_errors"]) == 0

    # Test Failed-Job Reprocessing
    reproc = client.post("/api/documents/reprocess-failed").json()
    time.sleep(1.0)

    overall_fc = sum(field_correct.values())
    overall_ft = sum(field_total.values())

    report = {
        "total_collected_files": len(manifest),
        "total_wall_clock_seconds": total_wall_s,
        "total_pages_and_sheets_processed": total_pages,
        "total_invoices_extracted": total_invoices,
        "status_breakdown": status_counts,
        "valid_processing_success_rate_pct": round(
            100.0 * (status_counts["completed"] + status_counts["needs_review"]) / 56.0, 2
        ),
        "corrupted_capture_rate_pct": round(100.0 * status_counts["failed"] / 4.0, 2),
        "extraction_accuracy": {
            "overall_field_accuracy_pct": round(100.0 * overall_fc / max(overall_ft, 1), 2),
            "line_item_detection_rate_pct": round(100.0 * line_item_hits / max(line_item_expected, 1), 2),
            "per_field_accuracy_pct": {
                f: round(100.0 * field_correct[f] / max(field_total[f], 1), 2) for f in fields
            },
        },
        "validation_rules_triggered": rule_counts,
        "cross_verification_summary": cv_summary,
        "search_verification": {
            "keyword_hits_INV_60D_001": s_kw["total"],
            "semantic_hits_kubernetes_cloud": s_sem["total"],
            "hybrid_hits_Nordic_Logistics": s_hyb["total"],
        },
        "manual_correction_and_reprocess": {
            "manual_correction_resolved_to_completed": correction_verified,
            "failed_jobs_reprocessed_count": len(reproc),
        },
        "by_category": {
            cat: {
                "count": st["count"],
                "pages": st["pages"],
                "completed": st["completed"],
                "needs_review": st["needs_review"],
                "failed": st["failed"],
                "avg_ms": round(sum(st["latencies_ms"]) / max(len(st["latencies_ms"]), 1), 1),
                "max_ms": max(st["latencies_ms"]) if st["latencies_ms"] else 0,
                "field_accuracy_pct": round(100.0 * st["field_correct"] / max(st["field_total"], 1), 2)
                if st["field_total"] > 0
                else None,
            }
            for cat, st in cat_stats.items()
        },
    }

    out_path = BACKEND_DIR / "data" / "batch_60_report.json"
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> None:
    manifest = generate_60_documents()
    print(f"Created {len(manifest)} collected documents in {COLLECTED_DIR}")
    report = run_live_60_test(manifest)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()

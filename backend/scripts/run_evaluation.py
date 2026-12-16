from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.ai_extractor import extract_invoices_from_document
from app.services.document_processor import DocumentProcessingError, process_document_file
from tests.helpers_dataset import (
    create_csv_file,
    create_digital_invoice_pdf,
    create_invoice_image_file,
    create_multipage_tiff,
    create_multisheet_xlsx,
    create_scanned_pdf,
)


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
    if field == "supplier_name" or field == "customer_name":
        ps, ts = _norm_str(pred), _norm_str(truth)
        return ps == ts or ts in ps or ps in ts
    if field == "invoice_number":
        return _norm_str(pred).replace("-", "") == _norm_str(truth).replace("-", "")
    return _norm_str(pred) == _norm_str(truth)


def build_labeled_dataset(work_dir: Path) -> List[Dict[str, Any]]:
    cases: List[Dict[str, Any]] = []

    # 1-5: Digital PDFs
    digital_specs = [
        ("dig_01.pdf", "INV-2026-101", "2026-09-01", "Apex Cloud Ltd", "Global Retail", 500.0, 50.0, 550.0, "USD", 0),
        ("dig_02.pdf", "INV-2026-102", "2026-09-05", "Nordic Freight", "Global Retail", 1200.0, 120.0, 1320.0, "USD", 0),
        ("dig_03.pdf", "INV-2026-103", "2026-09-10", "Vertex Labs", "Summit Corp", 850.0, 68.0, 918.0, "EUR", 2),
        ("dig_04_missing.pdf", None, "2026-09-12", "QuickPrint Co", "Summit Corp", 150.0, None, 165.0, "USD", 0),
        ("dig_05_1000p.pdf", "INV-2026-1000P", "2026-09-15", "MegaScale Systems", "Enterprise Co", 2400.0, 240.0, 2640.0, "USD", 999),
    ]
    for fname, inv_no, dt, sup, cust, sub, tax, tot, cur, extra_p in digital_specs:
        p = work_dir / fname
        items = [{"description": "Core Service Fee", "quantity": 1, "unit_price": sub, "line_total": sub}]
        create_digital_invoice_pdf(p, inv_no, dt, sup, cust, items, sub, tax, tot, cur, extra_filler_pages=extra_p)
        cases.append({
            "path": p,
            "ext": ".pdf",
            "category": "digital_pdf_1000p" if extra_p >= 500 else "digital_pdf",
            "expect_fail": False,
            "truth": {
                "invoice_number": inv_no,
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

    # 6-9: Scanned PDFs (OCR)
    scanned_specs = [
        ("scan_01.pdf", "INV-SCN-201", "2026-10-01", "Metro Office Supply", "Orion LLC", 300.0, 30.0, 330.0, False),
        ("scan_02.pdf", "INV-SCN-202", "2026-10-03", "Harbor Logistics", "Orion LLC", 640.0, 64.0, 704.0, False),
        ("scan_03_noisy.pdf", "INV-SCN-203", "2026-10-06", "Silverline Telecom", "Orion LLC", 420.0, 42.0, 462.0, True),
        ("scan_04.pdf", "INV-SCN-204", "2026-10-08", "Pacific Courier", "Beacon Inc", 180.0, 18.0, 198.0, False),
    ]
    for fname, inv_no, dt, sup, cust, sub, tax, tot, deg in scanned_specs:
        p = work_dir / fname
        lines = [
            "INVOICE",
            f"Supplier: {sup}",
            f"Bill To: {cust}",
            f"Invoice Number: {inv_no}",
            f"Invoice Date: {dt}",
            "Currency: USD",
            f"Consulting Package   1   {sub:.2f}   {sub:.2f}",
            f"Subtotal: ${sub:.2f}",
            f"Tax: ${tax:.2f}",
            f"Total: ${tot:.2f}",
        ]
        create_scanned_pdf(p, lines, degrade=deg)
        cases.append({
            "path": p,
            "ext": ".pdf",
            "category": "scanned_pdf_ocr",
            "expect_fail": False,
            "truth": {
                "invoice_number": inv_no,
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

    # 10-14: Images (PNG, JPG degraded/skewed, TIFF)
    img_specs = [
        ("img_01.png", ".png", "INV-IMG-301", "2026-10-11", "BlueSky Hosting", "Delta Co", 450.0, 45.0, 495.0, False, 0.0),
        ("img_02_skew.jpg", ".jpg", "INV-IMG-302", "2026-10-12", "Redwood Security", "Delta Co", 750.0, 75.0, 825.0, True, 3.2),
        ("img_03_noisy.png", ".png", "INV-IMG-303", "2026-10-14", "Summit Hardware", "Alpha Corp", 220.0, 22.0, 242.0, True, -2.1),
        ("img_04.jpg", ".jpg", "INV-IMG-304", "2026-10-15", "Evergreen Energy", "Alpha Corp", 900.0, 90.0, 990.0, False, 0.0),
    ]
    for fname, ext, inv_no, dt, sup, cust, sub, tax, tot, deg, skew in img_specs:
        p = work_dir / fname
        create_invoice_image_file(
            p,
            invoice_number=inv_no,
            invoice_date=dt,
            supplier=sup,
            customer=cust,
            items=[{"description": "Hardware Units", "quantity": 2, "unit_price": sub / 2, "line_total": sub}],
            subtotal=sub,
            tax=tax,
            total=tot,
            degrade=deg,
            skew_deg=skew,
        )
        cases.append({
            "path": p,
            "ext": ext,
            "category": "image_ocr",
            "expect_fail": False,
            "truth": {
                "invoice_number": inv_no,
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

    tiff_p = work_dir / "img_05_multi.tiff"
    create_multipage_tiff(
        tiff_p,
        [
            [
                "INVOICE",
                "Supplier: Horizon Print",
                "Bill To: Beta Corp",
                "Invoice Number: INV-TIF-305",
                "Invoice Date: 2026-10-18",
                "Subtotal: $310.00",
                "Tax: $31.00",
                "Total: $341.00",
            ],
            [
                "INVOICE",
                "Supplier: Horizon Print",
                "Bill To: Beta Corp",
                "Invoice Number: INV-TIF-305",
                "Invoice Date: 2026-10-18",
                "Attachment Page 2",
            ],
        ],
    )
    cases.append({
        "path": tiff_p,
        "ext": ".tiff",
        "category": "image_ocr",
        "expect_fail": False,
        "truth": {
            "invoice_number": "INV-TIF-305",
            "invoice_date": "2026-10-18",
            "supplier_name": "Horizon Print",
            "customer_name": "Beta Corp",
            "subtotal": 310.0,
            "tax": 31.0,
            "total": 341.0,
            "currency": "USD",
            "line_item_count": 0,
        },
    })

    # 15-18: Spreadsheets (XLSX & CSV)
    xlsx1 = work_dir / "sheet_01.xlsx"
    create_multisheet_xlsx(
        xlsx1,
        {
            "Invoices": [
                ["Invoice Number", "Invoice Date", "Supplier", "Customer", "Description", "Qty", "Unit Price", "Line Total", "Subtotal", "Tax", "Total", "Currency"],
                ["INV-XLS-401", "2026-11-01", "Apex Cloud Ltd", "Global Retail", "Cloud Compute", 1, 500.0, 500.0, 500.0, 50.0, 550.0, "USD"],
            ]
        },
    )
    cases.append({
        "path": xlsx1,
        "ext": ".xlsx",
        "category": "spreadsheet",
        "expect_fail": False,
        "truth": {
            "invoice_number": "INV-XLS-401",
            "invoice_date": "2026-11-01",
            "supplier_name": "Apex Cloud Ltd",
            "customer_name": "Global Retail",
            "subtotal": 500.0,
            "tax": 50.0,
            "total": 550.0,
            "currency": "USD",
            "line_item_count": 1,
        },
    })

    xlsx2 = work_dir / "sheet_02.xlsx"
    create_multisheet_xlsx(
        xlsx2,
        {
            "Q4": [
                ["Invoice_No", "Date", "Vendor", "Client", "Subtotal", "Tax", "Total", "Currency"],
                ["INV-XLS-402", "2026-11-02", "Nordic Freight", "Global Retail", 1200.0, 120.0, 1320.0, "USD"],
            ]
        },
    )
    cases.append({
        "path": xlsx2,
        "ext": ".xlsx",
        "category": "spreadsheet",
        "expect_fail": False,
        "truth": {
            "invoice_number": "INV-XLS-402",
            "invoice_date": "2026-11-02",
            "supplier_name": "Nordic Freight",
            "customer_name": "Global Retail",
            "subtotal": 1200.0,
            "tax": 120.0,
            "total": 1320.0,
            "currency": "USD",
            "line_item_count": 0,
        },
    })

    csv1 = work_dir / "sheet_03.csv"
    create_csv_file(
        csv1,
        ["Invoice Number", "Invoice Date", "Supplier", "Customer", "Description", "Quantity", "Unit Price", "Line Total", "Subtotal", "Tax", "Total", "Currency"],
        [["INV-CSV-403", "2026-11-03", "Vertex Labs", "Summit Corp", "Analytics Suite", 2, 425.0, 850.0, 850.0, 68.0, 918.0, "EUR"]],
    )
    cases.append({
        "path": csv1,
        "ext": ".csv",
        "category": "spreadsheet",
        "expect_fail": False,
        "truth": {
            "invoice_number": "INV-CSV-403",
            "invoice_date": "2026-11-03",
            "supplier_name": "Vertex Labs",
            "customer_name": "Summit Corp",
            "subtotal": 850.0,
            "tax": 68.0,
            "total": 918.0,
            "currency": "EUR",
            "line_item_count": 1,
        },
    })

    csv2 = work_dir / "sheet_04_semi.csv"
    create_csv_file(
        csv2,
        ["Invoice_No", "Date", "Vendor", "Customer", "Subtotal", "Tax", "Total", "Currency"],
        [["INV-CSV-404", "2026-11-04", "EuroParts GmbH", "FinCorp", "500.00", "95.00", "595.00", "EUR"]],
        delimiter=";",
        encoding="latin-1",
    )
    cases.append({
        "path": csv2,
        "ext": ".csv",
        "category": "spreadsheet",
        "expect_fail": False,
        "truth": {
            "invoice_number": "INV-CSV-404",
            "invoice_date": "2026-11-04",
            "supplier_name": "EuroParts GmbH",
            "customer_name": "FinCorp",
            "subtotal": 500.0,
            "tax": 95.0,
            "total": 595.0,
            "currency": "EUR",
            "line_item_count": 0,
        },
    })

    # 19-22: Corrupted failure scenarios
    bad_pdf = work_dir / "corrupt_01.pdf"
    bad_pdf.write_bytes(b"%PDF-1.5\ncorrupt_stream")
    cases.append({"path": bad_pdf, "ext": ".pdf", "category": "corrupted", "expect_fail": True, "truth": {}})

    bad_jpg = work_dir / "corrupt_02.jpg"
    bad_jpg.write_bytes(b"\xff\xd8\xff\xe0bad_jpeg")
    cases.append({"path": bad_jpg, "ext": ".jpg", "category": "corrupted", "expect_fail": True, "truth": {}})

    bad_xlsx = work_dir / "corrupt_03.xlsx"
    bad_xlsx.write_bytes(b"PK\x03\x04broken_zip")
    cases.append({"path": bad_xlsx, "ext": ".xlsx", "category": "corrupted", "expect_fail": True, "truth": {}})

    empty_csv = work_dir / "corrupt_04_empty.csv"
    empty_csv.write_bytes(b"")
    cases.append({"path": empty_csv, "ext": ".csv", "category": "corrupted", "expect_fail": True, "truth": {}})

    return cases


def main() -> None:
    fields = ["invoice_number", "invoice_date", "supplier_name", "customer_name", "subtotal", "tax", "total", "currency"]
    with tempfile.TemporaryDirectory() as tmp:
        work_dir = Path(tmp)
        dataset = build_labeled_dataset(work_dir)

        field_correct = {f: 0 for f in fields}
        field_total = {f: 0 for f in fields}
        by_category: Dict[str, Dict[str, Any]] = {}
        line_item_hits = 0
        line_item_expected = 0

        total_docs = len(dataset)
        valid_docs = 0
        valid_succeeded = 0
        corrupt_docs = 0
        corrupt_caught = 0
        unexpected_failures = 0

        for case in dataset:
            cat = case["category"]
            cat_stat = by_category.setdefault(
                cat,
                {"count": 0, "succeeded": 0, "failed": 0, "latencies_ms": [], "field_correct": 0, "field_total": 0, "pages": 0},
            )
            cat_stat["count"] += 1

            t0 = time.perf_counter()
            try:
                proc = process_document_file(case["path"], case["ext"])
                extracted = extract_invoices_from_document(proc, filename=case["path"].name)
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                cat_stat["latencies_ms"].append(elapsed_ms)
                cat_stat["pages"] += proc.page_count

                if case["expect_fail"]:
                    unexpected_failures += 1
                    continue

                valid_docs += 1
                valid_succeeded += 1
                cat_stat["succeeded"] += 1

                pred = extracted[0] if extracted else None
                truth = case["truth"]
                for f in fields:
                    field_total[f] += 1
                    cat_stat["field_total"] += 1
                    pred_val = getattr(pred, f) if pred else None
                    if _field_match(f, pred_val, truth.get(f)):
                        field_correct[f] += 1
                        cat_stat["field_correct"] += 1

                if truth.get("line_item_count", 0) > 0:
                    line_item_expected += 1
                    if pred and len(pred.line_items) >= truth["line_item_count"]:
                        line_item_hits += 1

            except DocumentProcessingError:
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                cat_stat["latencies_ms"].append(elapsed_ms)
                cat_stat["failed"] += 1
                if case["expect_fail"]:
                    corrupt_docs += 1
                    corrupt_caught += 1
                else:
                    valid_docs += 1
                    unexpected_failures += 1

        overall_field_correct = sum(field_correct.values())
        overall_field_total = sum(field_total.values())

        report = {
            "dataset_summary": {
                "total_documents": total_docs,
                "valid_documents": valid_docs,
                "corrupted_documents": corrupt_docs,
                "valid_document_success_rate_pct": round(100.0 * valid_succeeded / max(valid_docs, 1), 2),
                "corrupted_error_capture_rate_pct": round(100.0 * corrupt_caught / max(corrupt_docs, 1), 2),
                "overall_pipeline_success_rate_pct": round(100.0 * valid_succeeded / total_docs, 2),
                "overall_pipeline_failure_rate_pct": round(100.0 * (corrupt_caught + unexpected_failures) / total_docs, 2),
                "unexpected_failure_rate_pct": round(100.0 * unexpected_failures / max(valid_docs, 1), 2),
            },
            "extraction_accuracy": {
                "overall_field_accuracy_pct": round(100.0 * overall_field_correct / max(overall_field_total, 1), 2),
                "line_item_detection_rate_pct": round(100.0 * line_item_hits / max(line_item_expected, 1), 2),
                "per_field_accuracy_pct": {
                    f: round(100.0 * field_correct[f] / max(field_total[f], 1), 2) for f in fields
                },
            },
            "by_category": {
                cat: {
                    "count": st["count"],
                    "pages": st["pages"],
                    "succeeded": st["succeeded"],
                    "failed": st["failed"],
                    "avg_ms": round(sum(st["latencies_ms"]) / max(len(st["latencies_ms"]), 1), 2),
                    "max_ms": round(max(st["latencies_ms"]), 2) if st["latencies_ms"] else 0.0,
                    "field_accuracy_pct": round(100.0 * st["field_correct"] / max(st["field_total"], 1), 2)
                    if st["field_total"] > 0
                    else None,
                }
                for cat, st in by_category.items()
            },
        }

        out_file = BACKEND_DIR / "data" / "evaluation_metrics.json"
        out_file.parent.mkdir(parents=True, exist_ok=True)
        out_file.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()

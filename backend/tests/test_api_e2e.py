from __future__ import annotations

import time
from pathlib import Path

from fastapi.testclient import TestClient

from tests.helpers_dataset import create_csv_file, create_digital_invoice_pdf


def _wait_for_doc(client: TestClient, doc_id: str, timeout_s: float = 15.0) -> dict:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        r = client.get(f"/api/documents/{doc_id}/status")
        assert r.status_code == 200
        data = r.json()
        if data["status"] in ("completed", "needs_review", "failed"):
            return data
        time.sleep(0.15)
    raise AssertionError(f"Document {doc_id} did not finish processing within {timeout_s}s")


def test_api_upload_search_correction_reprocess_and_security(isolated_env: Path):
    from app.main import app

    pdf_ok = isolated_env / "acme_ok.pdf"
    create_digital_invoice_pdf(
        pdf_ok,
        invoice_number="INV-API-100",
        invoice_date="2026-11-02",
        supplier="Acme Cloud Services",
        customer="Vertex Corp",
        items=[{"description": "Kubernetes Cluster Hosting", "quantity": 2, "unit_price": 150.0, "line_total": 300.0}],
        subtotal=300.0,
        tax=30.0,
        total=330.0,
    )

    pdf_bad_math = isolated_env / "acme_fixme.pdf"
    create_digital_invoice_pdf(
        pdf_bad_math,
        invoice_number="INV-API-200",
        invoice_date="2026-11-03",
        supplier="Delta Freight",
        customer="Vertex Corp",
        items=[{"description": "Air Cargo", "quantity": 1, "unit_price": 200.0, "line_total": 200.0}],
        subtotal=200.0,
        tax=20.0,
        total=250.0,  # intentional mismatch -> needs_review
    )

    csv_ledger = isolated_env / "ledger.csv"
    create_csv_file(
        csv_ledger,
        ["Invoice Number", "Invoice Date", "Supplier", "Customer", "Subtotal", "Tax", "Total", "Currency"],
        [["INV-API-100", "2026-11-02", "Acme Cloud Services", "Vertex Corp", 300.0, 30.0, 330.0, "USD"]],
    )

    corrupt_pdf = isolated_env / "broken.pdf"
    corrupt_pdf.write_bytes(b"%PDF-1.4\nbroken")

    with TestClient(app) as client:
        # 1. Health check
        assert client.get("/api/health").status_code == 200

        # 2. Security: reject disallowed executable payload
        bad_res = client.post(
            "/api/documents/upload",
            files=[("files", ("payload.exe", b"MZ\x90\x00evil", "application/octet-stream"))],
        )
        assert bad_res.status_code == 400

        # 3. Multi-file upload
        with open(pdf_ok, "rb") as f1, open(pdf_bad_math, "rb") as f2, open(csv_ledger, "rb") as f3, open(corrupt_pdf, "rb") as f4:
            up = client.post(
                "/api/documents/upload",
                files=[
                    ("files", ("acme_ok.pdf", f1, "application/pdf")),
                    ("files", ("acme_fixme.pdf", f2, "application/pdf")),
                    ("files", ("ledger.csv", f3, "text/csv")),
                    ("files", ("broken.pdf", f4, "application/pdf")),
                ],
            )
        assert up.status_code == 202
        uploaded = up.json()["uploaded"]
        assert len(uploaded) == 4

        ids_by_name = {item["filename"]: item["id"] for item in uploaded}
        st_ok = _wait_for_doc(client, ids_by_name["acme_ok.pdf"])
        st_fix = _wait_for_doc(client, ids_by_name["acme_fixme.pdf"])
        st_csv = _wait_for_doc(client, ids_by_name["ledger.csv"])
        st_bad = _wait_for_doc(client, ids_by_name["broken.pdf"])

        assert st_ok["status"] == "completed"
        assert st_fix["status"] == "needs_review"
        assert st_csv["status"] == "completed"
        assert st_bad["status"] == "failed"

        # 4. Paginated pages endpoint
        pages_resp = client.get(f"/api/documents/{ids_by_name['acme_ok.pdf']}/pages?page_from=1&limit=5")
        assert pages_resp.status_code == 200
        assert len(pages_resp.json()) == 1

        # 5. Manual correction clears needs_review and logs audit history
        detail_fix = client.get(f"/api/documents/{ids_by_name['acme_fixme.pdf']}").json()
        inv_id = detail_fix["invoices"][0]["id"]
        patch = client.patch(
            f"/api/documents/{ids_by_name['acme_fixme.pdf']}/invoices/{inv_id}",
            json={
                "invoice_number": "INV-API-200",
                "invoice_date": "2026-11-03",
                "supplier_name": "Delta Freight",
                "customer_name": "Vertex Corp",
                "subtotal": 200.0,
                "tax": 20.0,
                "total": 220.0,
                "currency": "USD",
                "actor": "qa_reviewer",
                "comment": "Fixed total typo from 250 to 220",
            },
        )
        assert patch.status_code == 200
        assert patch.json()["verified_by_human"] is True
        assert patch.json()["needs_review"] is False

        detail_after = client.get(f"/api/documents/{ids_by_name['acme_fixme.pdf']}").json()
        assert detail_after["status"] == "completed"
        assert any(h["event_type"] == "corrected" and h["actor"] == "qa_reviewer" for h in detail_after["history"])

        # 6. Search (keyword + semantic + hybrid)
        kw_res = client.get("/api/search", params={"q": "Kubernetes", "mode": "keyword"}).json()
        assert kw_res["total"] >= 1
        assert kw_res["results"][0]["document"]["filename"] == "acme_ok.pdf"

        sem_res = client.get("/api/search", params={"q": "cloud cluster hosting", "mode": "semantic"}).json()
        assert sem_res["total"] >= 1

        # 7. Cross-verification API
        cv_run = client.post("/api/cross-verify/run")
        assert cv_run.status_code == 200
        cv_list = client.get("/api/cross-verify", params={"verification_type": "pdf_excel"}).json()
        assert any(item["match_key"] == "INV-API-100" and item["status"] == "matched" for item in cv_list)

        # 8. Failed-job reprocessing
        reprocess_res = client.post("/api/documents/reprocess-failed")
        assert reprocess_res.status_code == 202
        assert len(reprocess_res.json()) == 1
        st_bad_retry = _wait_for_doc(client, ids_by_name["broken.pdf"])
        assert st_bad_retry["status"] == "failed"

        # 9. Dashboard stats
        stats = client.get("/api/stats").json()
        assert stats["total_documents"] == 4
        assert stats["completed"] == 3
        assert stats["failed"] == 1

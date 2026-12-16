from __future__ import annotations

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from tests.helpers_dataset import (
    create_csv_file,
    create_digital_invoice_pdf,
    create_invoice_image_file,
    create_multipage_tiff,
    create_multisheet_xlsx,
    create_scanned_pdf,
)


def main() -> None:
    out_dir = BACKEND_DIR / "data" / "sample_dataset"
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. Clean digital invoice PDF (matches Excel)
    create_digital_invoice_pdf(
        out_dir / "01_apex_cloud_invoice.pdf",
        invoice_number="INV-2026-101",
        invoice_date="2026-11-01",
        supplier="Apex Cloud Ltd",
        customer="Global Retail Corp",
        items=[{"description": "Managed Kubernetes Cluster", "quantity": 2, "unit_price": 250.0, "line_total": 500.0}],
        subtotal=500.0,
        tax=50.0,
        total=550.0,
    )

    # 2. Digital PDF with arithmetic discrepancy & Excel mismatch
    create_digital_invoice_pdf(
        out_dir / "02_nova_freight_mismatch.pdf",
        invoice_number="INV-2026-102",
        invoice_date="2026-11-02",
        supplier="Nova Freight Logistics",
        customer="Global Retail Corp",
        items=[{"description": "Container Express", "quantity": 1, "unit_price": 800.0, "line_total": 800.0}],
        subtotal=800.0,
        tax=80.0,
        total=925.0,  # Intentional math error (should be 880.00)
    )

    # 3. 1000-page large digital PDF
    create_digital_invoice_pdf(
        out_dir / "03_enterprise_1000pages.pdf",
        invoice_number="INV-2026-1000P",
        invoice_date="2026-11-05",
        supplier="MegaScale Systems",
        customer="Global Retail Corp",
        items=[{"description": "Annual Data Warehouse", "quantity": 1, "unit_price": 2400.0, "line_total": 2400.0}],
        subtotal=2400.0,
        tax=240.0,
        total=2640.0,
        extra_filler_pages=999,
    )

    # 4. Scanned PDF (image-only OCR)
    create_scanned_pdf(
        out_dir / "04_scanned_nordic_invoice.pdf",
        [
            "INVOICE",
            "Supplier: Nordic Supply GmbH",
            "Bill To: Global Retail Corp",
            "Invoice Number: INV-2026-103",
            "Invoice Date: 2026-11-06",
            "Currency: USD",
            "Industrial Sensors   3   100.00   300.00",
            "Subtotal: $300.00",
            "Tax: $30.00",
            "Total: $330.00",
        ],
    )

    # 5. Degraded/skewed JPG image
    create_invoice_image_file(
        out_dir / "05_skewed_noisy_scan.jpg",
        invoice_number="INV-2026-104",
        invoice_date="2026-11-08",
        supplier="Summit Packaging Co",
        customer="Global Retail Corp",
        items=[{"description": "Shipping Cartons", "quantity": 10, "unit_price": 25.0, "line_total": 250.0}],
        subtotal=250.0,
        tax=25.0,
        total=275.0,
        degrade=True,
        skew_deg=3.0,
    )

    # 6. Multi-page TIFF
    create_multipage_tiff(
        out_dir / "06_multipage_receipt.tiff",
        [
            [
                "INVOICE",
                "Supplier: Horizon Print LLC",
                "Bill To: Global Retail Corp",
                "Invoice Number: INV-2026-105",
                "Invoice Date: 2026-11-09",
                "Subtotal: $150.00",
                "Tax: $15.00",
                "Total: $165.00",
            ],
            [
                "INVOICE",
                "Supplier: Horizon Print LLC",
                "Invoice Number: INV-2026-105",
                "Delivery Confirmation Page 2",
            ],
        ],
    )

    # 7. Excel ledger for PDF-Excel cross-verification
    create_multisheet_xlsx(
        out_dir / "07_finance_ledger.xlsx",
        {
            "AP_Ledger": [
                ["Invoice Number", "Invoice Date", "Supplier", "Customer", "Subtotal", "Tax", "Total", "Currency"],
                ["INV-2026-101", "2026-11-01", "Apex Cloud Ltd", "Global Retail Corp", 500.0, 50.0, 550.0, "USD"],
                ["INV-2026-102", "2026-11-02", "Nova Freight Logistics", "Global Retail Corp", 800.0, 80.0, 880.0, "USD"],
                ["INV-2026-103", "2026-11-06", "Nordic Supply GmbH", "Global Retail Corp", 300.0, 30.0, 330.0, "USD"],
            ]
        },
    )

    # 8. Semicolon CSV
    create_csv_file(
        out_dir / "08_eu_vendor_ledger.csv",
        ["Invoice_No", "Date", "Vendor", "Customer", "Subtotal", "Tax", "Total", "Currency"],
        [["INV-2026-106", "2026-11-10", "EuroParts GmbH", "Global Retail Corp", "400.00", "76.00", "476.00", "EUR"]],
        delimiter=";",
        encoding="latin-1",
    )

    # 9. Corrupted PDF to demo failure handling & reprocessing
    (out_dir / "09_corrupted_sample.pdf").write_bytes(b"%PDF-1.7\ncorrupted_bytes_for_demo")

    print(f"Generated 9 sample documents in {out_dir}")


if __name__ == "__main__":
    main()

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.config import settings
from app.database import (
    CrossVerificationResult,
    Document,
    ExtractedInvoice,
    ValidationErrorRecord,
)


def _norm_inv_num(val: Optional[str]) -> str:
    if not val:
        return ""
    return re.sub(r"[^A-Z0-9]", "", val.upper())


def _norm_text(val: Optional[str]) -> str:
    if not val:
        return ""
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", val.lower())).strip()


def _same_supplier(a: Optional[str], b: Optional[str]) -> bool:
    na, nb = _norm_text(a), _norm_text(b)
    if not na or not nb:
        return True
    return na == nb or na in nb or nb in na


def validate_document_invoices(db: Session, document: Document) -> Tuple[int, bool]:
    """
    Validate all extracted invoices for a document, persist ValidationErrorRecord rows,
    update invoice.needs_review, and return (total_unresolved_errors, doc_needs_review).
    """
    # Clear previous auto-generated validation errors for re-validation
    db.query(ValidationErrorRecord).filter(ValidationErrorRecord.document_id == document.id).delete()
    db.flush()

    tol = settings.amount_tolerance
    new_errors: List[ValidationErrorRecord] = []
    doc_needs_review = False

    # 1. File-level duplicate hash check
    dup_hash_doc = (
        db.query(Document)
        .filter(Document.file_sha256 == document.file_sha256, Document.id != document.id)
        .first()
    )
    if dup_hash_doc is not None:
        new_errors.append(
            ValidationErrorRecord(
                document_id=document.id,
                invoice_id=None,
                rule_code="DUPLICATE_FILE_HASH",
                severity="warning",
                field_name="file_sha256",
                message=f"Exact file binary matches previously uploaded '{dup_hash_doc.filename}'",
                expected_value="Unique file content",
                actual_value=document.file_sha256[:16],
            )
        )
        doc_needs_review = True

    if not document.invoices:
        new_errors.append(
            ValidationErrorRecord(
                document_id=document.id,
                invoice_id=None,
                rule_code="NO_INVOICE_EXTRACTED",
                severity="error",
                field_name="document",
                message="No structured invoice or receipt fields could be extracted from document",
                expected_value=">= 1 extracted record",
                actual_value="0",
            )
        )
        doc_needs_review = True

    for inv in document.invoices:
        inv_errors: List[ValidationErrorRecord] = []

        # Rule 1: Required fields
        required = [
            ("invoice_number", inv.invoice_number),
            ("invoice_date", inv.invoice_date),
            ("supplier_name", inv.supplier_name),
            ("total", inv.total),
        ]
        for fname, fval in required:
            if fval is None or (isinstance(fval, str) and not fval.strip()):
                inv_errors.append(
                    ValidationErrorRecord(
                        document_id=document.id,
                        invoice_id=inv.id,
                        rule_code="MISSING_REQUIRED_FIELD",
                        severity="error",
                        field_name=fname,
                        message=f"Required field '{fname}' is missing or could not be extracted reliably",
                        expected_value="Non-empty value",
                        actual_value="null",
                    )
                )

        # Rule 2: Date validity
        if inv.invoice_date:
            try:
                dt = datetime.strptime(inv.invoice_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
                if dt > datetime.now(timezone.utc) + timedelta(days=7):
                    inv_errors.append(
                        ValidationErrorRecord(
                            document_id=document.id,
                            invoice_id=inv.id,
                            rule_code="FUTURE_INVOICE_DATE",
                            severity="warning",
                            field_name="invoice_date",
                            message=f"Invoice date '{inv.invoice_date}' is in the future",
                            expected_value="<= today",
                            actual_value=inv.invoice_date,
                        )
                    )
            except ValueError:
                inv_errors.append(
                    ValidationErrorRecord(
                        document_id=document.id,
                        invoice_id=inv.id,
                        rule_code="INVALID_DATE_FORMAT",
                        severity="error",
                        field_name="invoice_date",
                        message=f"Invoice date '{inv.invoice_date}' is not a valid YYYY-MM-DD date",
                        expected_value="YYYY-MM-DD",
                        actual_value=inv.invoice_date,
                    )
                )

        # Rule 3: Numeric sanity
        for fname, num_val in (("subtotal", inv.subtotal), ("tax", inv.tax), ("total", inv.total)):
            if num_val is not None and num_val < 0:
                inv_errors.append(
                    ValidationErrorRecord(
                        document_id=document.id,
                        invoice_id=inv.id,
                        rule_code="INVALID_NUMERIC_VALUE",
                        severity="error",
                        field_name=fname,
                        message=f"Negative monetary value {num_val} detected for '{fname}'",
                        expected_value=">= 0.00",
                        actual_value=str(num_val),
                    )
                )

        if inv.subtotal is not None and inv.tax is not None and inv.subtotal > 0:
            if inv.tax > inv.subtotal * 0.50:
                inv_errors.append(
                    ValidationErrorRecord(
                        document_id=document.id,
                        invoice_id=inv.id,
                        rule_code="ANOMALOUS_TAX_RATE",
                        severity="warning",
                        field_name="tax",
                        message=f"Tax ({inv.tax:.2f}) exceeds 50% of subtotal ({inv.subtotal:.2f})",
                        expected_value=f"<= {inv.subtotal * 0.50:.2f}",
                        actual_value=f"{inv.tax:.2f}",
                    )
                )

        # Rule 4: Line-item arithmetic and subtotal reconciliation
        line_sum = 0.0
        has_line_totals = False
        for li in inv.line_items:
            if li.quantity is not None and li.quantity <= 0:
                inv_errors.append(
                    ValidationErrorRecord(
                        document_id=document.id,
                        invoice_id=inv.id,
                        rule_code="INVALID_NUMERIC_VALUE",
                        severity="error",
                        field_name=f"line_items[{li.line_index}].quantity",
                        message=f"Line item #{li.line_index + 1} has non-positive quantity ({li.quantity})",
                        expected_value="> 0",
                        actual_value=str(li.quantity),
                    )
                )
            if li.unit_price is not None and li.unit_price < 0:
                inv_errors.append(
                    ValidationErrorRecord(
                        document_id=document.id,
                        invoice_id=inv.id,
                        rule_code="INVALID_NUMERIC_VALUE",
                        severity="error",
                        field_name=f"line_items[{li.line_index}].unit_price",
                        message=f"Line item #{li.line_index + 1} has negative unit price ({li.unit_price})",
                        expected_value=">= 0",
                        actual_value=str(li.unit_price),
                    )
                )
            if li.quantity is not None and li.unit_price is not None and li.line_total is not None:
                expected_lt = round(li.quantity * li.unit_price, 2)
                if abs(expected_lt - li.line_total) > tol:
                    inv_errors.append(
                        ValidationErrorRecord(
                            document_id=document.id,
                            invoice_id=inv.id,
                            rule_code="LINE_ITEM_CALC_MISMATCH",
                            severity="error",
                            field_name=f"line_items[{li.line_index}].line_total",
                            message=(
                                f"Line item #{li.line_index + 1} ({li.description or 'item'}): "
                                f"qty ({li.quantity}) * unit_price ({li.unit_price:.2f}) = {expected_lt:.2f} "
                                f"!= line_total ({li.line_total:.2f})"
                            ),
                            expected_value=f"{expected_lt:.2f}",
                            actual_value=f"{li.line_total:.2f}",
                        )
                    )
            if li.line_total is not None:
                has_line_totals = True
                line_sum += li.line_total

        if has_line_totals and inv.subtotal is not None:
            line_sum_r = round(line_sum, 2)
            if abs(line_sum_r - inv.subtotal) > tol:
                inv_errors.append(
                    ValidationErrorRecord(
                        document_id=document.id,
                        invoice_id=inv.id,
                        rule_code="LINE_ITEMS_SUBTOTAL_MISMATCH",
                        severity="error",
                        field_name="subtotal",
                        message=f"Sum of line items ({line_sum_r:.2f}) does not match subtotal ({inv.subtotal:.2f})",
                        expected_value=f"{line_sum_r:.2f}",
                        actual_value=f"{inv.subtotal:.2f}",
                    )
                )

        # Rule 5: Subtotal + Tax == Total
        if inv.subtotal is not None and inv.tax is not None and inv.total is not None:
            expected_total = round(inv.subtotal + inv.tax, 2)
            if abs(expected_total - inv.total) > tol:
                inv_errors.append(
                    ValidationErrorRecord(
                        document_id=document.id,
                        invoice_id=inv.id,
                        rule_code="SUBTOTAL_TAX_TOTAL_MISMATCH",
                        severity="error",
                        field_name="total",
                        message=(
                            f"Subtotal ({inv.subtotal:.2f}) + Tax ({inv.tax:.2f}) = {expected_total:.2f} "
                            f"!= Total ({inv.total:.2f})"
                        ),
                        expected_value=f"{expected_total:.2f}",
                        actual_value=f"{inv.total:.2f}",
                    )
                )
        elif inv.subtotal is not None and inv.tax is None and inv.total is not None:
            if abs(inv.subtotal - inv.total) > tol:
                inv_errors.append(
                    ValidationErrorRecord(
                        document_id=document.id,
                        invoice_id=inv.id,
                        rule_code="SUBTOTAL_TOTAL_MISMATCH_MISSING_TAX",
                        severity="warning",
                        field_name="tax",
                        message=(
                            f"Subtotal ({inv.subtotal:.2f}) differs from Total ({inv.total:.2f}) "
                            f"and tax field is missing"
                        ),
                        expected_value=f"{round(inv.total - inv.subtotal, 2):.2f}",
                        actual_value="null",
                    )
                )

        # Rule 6: Duplicate invoice number detection across other documents
        if inv.invoice_number:
            norm_inv = _norm_inv_num(inv.invoice_number)
            candidates = (
                db.query(ExtractedInvoice)
                .filter(
                    ExtractedInvoice.document_id != document.id,
                    ExtractedInvoice.invoice_number.isnot(None),
                )
                .all()
            )
            for other in candidates:
                if _norm_inv_num(other.invoice_number) == norm_inv and _same_supplier(inv.supplier_name, other.supplier_name):
                    # Note: if other is a spreadsheet ledger, it's cross-referenced rather than duplicate invoice,
                    # whereas same-family (pdf vs pdf) or identical invoice number is flagged!
                    other_doc = db.get(Document, other.document_id)
                    other_ext = other_doc.file_extension.lower() if other_doc else ""
                    doc_ext = document.file_extension.lower()
                    same_family = (doc_ext in {".xlsx", ".xls", ".csv"}) == (other_ext in {".xlsx", ".xls", ".csv"})
                    if same_family:
                        inv_errors.append(
                            ValidationErrorRecord(
                                document_id=document.id,
                                invoice_id=inv.id,
                                rule_code="DUPLICATE_INVOICE",
                                severity="error",
                                field_name="invoice_number",
                                message=(
                                    f"Duplicate invoice '{inv.invoice_number}' for supplier "
                                    f"'{inv.supplier_name or 'Unknown'}' also found in '{other_doc.filename if other_doc else other.document_id}'"
                                ),
                                expected_value="Unique invoice_number per supplier",
                                actual_value=inv.invoice_number,
                            )
                        )
                        break

        # Rule 7: Low extraction confidence check (skip if already verified by human)
        if not inv.verified_by_human:
            try:
                confs = json.loads(inv.confidence_json or "{}")
            except Exception:
                confs = {}
            for critical in ("invoice_number", "invoice_date", "supplier_name", "total"):
                cval = confs.get(critical)
                if cval is not None and 0 < float(cval) < 0.65:
                    inv_errors.append(
                        ValidationErrorRecord(
                            document_id=document.id,
                            invoice_id=inv.id,
                            rule_code="LOW_EXTRACTION_CONFIDENCE",
                            severity="warning",
                            field_name=critical,
                            message=f"Low confidence ({float(cval):.2f}) on extracted field '{critical}'",
                            expected_value=">= 0.65",
                            actual_value=f"{float(cval):.2f}",
                        )
                    )

        inv.needs_review = any(e.severity in ("error", "warning") for e in inv_errors)
        if inv.needs_review:
            doc_needs_review = True
        new_errors.extend(inv_errors)

    for err in new_errors:
        db.add(err)
    db.flush()
    return len(new_errors), doc_needs_review


def _doc_family(ext: str) -> str:
    return "spreadsheet" if ext.lower() in {".xlsx", ".xls", ".csv"} else "pdf_image"


def _compare_invoice_pair(
    src: ExtractedInvoice,
    tgt: ExtractedInvoice,
    tol: float,
) -> List[Dict[str, Any]]:
    discrepancies: List[Dict[str, Any]] = []

    if src.supplier_name and tgt.supplier_name and not _same_supplier(src.supplier_name, tgt.supplier_name):
        discrepancies.append({
            "field": "supplier_name",
            "source_value": src.supplier_name,
            "target_value": tgt.supplier_name,
        })

    if src.invoice_date and tgt.invoice_date and src.invoice_date != tgt.invoice_date:
        discrepancies.append({
            "field": "invoice_date",
            "source_value": src.invoice_date,
            "target_value": tgt.invoice_date,
        })

    if src.currency and tgt.currency and src.currency.upper() != tgt.currency.upper():
        discrepancies.append({
            "field": "currency",
            "source_value": src.currency,
            "target_value": tgt.currency,
        })

    for num_field in ("subtotal", "tax", "total"):
        sv = getattr(src, num_field)
        tv = getattr(tgt, num_field)
        if sv is not None and tv is not None and abs(sv - tv) > tol:
            discrepancies.append({
                "field": num_field,
                "source_value": round(sv, 2),
                "target_value": round(tv, 2),
                "difference": round(sv - tv, 2),
            })

    return discrepancies


def run_cross_verification(db: Session) -> List[CrossVerificationResult]:
    """
    Execute PDF-vs-PDF and PDF-vs-Excel/CSV cross-verification across all processed invoices.
    Replaces previous cross-verification snapshots cleanly.
    """
    db.query(CrossVerificationResult).delete()
    db.flush()

    tol = settings.amount_tolerance
    docs = db.query(Document).filter(Document.status.in_(["completed", "needs_review"])).all()
    doc_map = {d.id: d for d in docs}

    pdf_invoices: List[Tuple[Document, ExtractedInvoice]] = []
    sheet_invoices: List[Tuple[Document, ExtractedInvoice]] = []

    for d in docs:
        fam = _doc_family(d.file_extension)
        for inv in d.invoices:
            if fam == "spreadsheet":
                sheet_invoices.append((d, inv))
            else:
                pdf_invoices.append((d, inv))

    results: List[CrossVerificationResult] = []
    seen_pdf_pairs = set()

    # 1. PDF-vs-PDF cross-verification (by normalized invoice_number)
    by_inv_num: Dict[str, List[Tuple[Document, ExtractedInvoice]]] = {}
    for d, inv in pdf_invoices:
        key = _norm_inv_num(inv.invoice_number)
        if key:
            by_inv_num.setdefault(key, []).append((d, inv))

    for key, group in by_inv_num.items():
        if len(group) < 2:
            continue
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                d1, inv1 = group[i]
                d2, inv2 = group[j]
                if d1.id == d2.id:
                    continue
                pair_id = tuple(sorted((inv1.id, inv2.id)))
                if pair_id in seen_pdf_pairs:
                    continue
                seen_pdf_pairs.add(pair_id)

                diffs = _compare_invoice_pair(inv1, inv2, tol)
                status = "mismatch" if diffs else "matched"
                rec = CrossVerificationResult(
                    source_document_id=d1.id,
                    target_document_id=d2.id,
                    source_invoice_id=inv1.id,
                    target_invoice_id=inv2.id,
                    verification_type="pdf_pdf",
                    match_key=inv1.invoice_number or key,
                    status=status,
                    discrepancies_json=json.dumps(diffs),
                )
                db.add(rec)
                results.append(rec)

    # 2. PDF-vs-Excel/CSV cross-verification
    if sheet_invoices:
        sheet_by_inv: Dict[str, List[Tuple[Document, ExtractedInvoice]]] = {}
        for sd, sinv in sheet_invoices:
            key = _norm_inv_num(sinv.invoice_number)
            if key:
                sheet_by_inv.setdefault(key, []).append((sd, sinv))

        for pd_doc, pinv in pdf_invoices:
            key = _norm_inv_num(pinv.invoice_number)
            matches = sheet_by_inv.get(key, []) if key else []
            if not matches:
                # Try matching by supplier + exact total if invoice number is missing
                for sd, sinv in sheet_invoices:
                    if (
                        pinv.total is not None
                        and sinv.total is not None
                        and abs(pinv.total - sinv.total) <= tol
                        and pinv.supplier_name
                        and sinv.supplier_name
                        and _same_supplier(pinv.supplier_name, sinv.supplier_name)
                    ):
                        matches.append((sd, sinv))

            if not matches:
                # Record missing counterpart against the first spreadsheet for visibility
                first_sheet_doc = sheet_invoices[0][0]
                rec = CrossVerificationResult(
                    source_document_id=pd_doc.id,
                    target_document_id=first_sheet_doc.id,
                    source_invoice_id=pinv.id,
                    target_invoice_id=None,
                    verification_type="pdf_excel",
                    match_key=pinv.invoice_number or f"{pinv.supplier_name or 'Unknown'}:{pinv.total}",
                    status="missing_counterpart",
                    discrepancies_json=json.dumps([
                        {
                            "field": "record",
                            "source_value": pinv.invoice_number or pd_doc.filename,
                            "target_value": "Not found in spreadsheet ledger",
                        }
                    ]),
                )
                db.add(rec)
                results.append(rec)
            else:
                for sd, sinv in matches:
                    diffs = _compare_invoice_pair(pinv, sinv, tol)
                    status = "mismatch" if diffs else "matched"
                    rec = CrossVerificationResult(
                        source_document_id=pd_doc.id,
                        target_document_id=sd.id,
                        source_invoice_id=pinv.id,
                        target_invoice_id=sinv.id,
                        verification_type="pdf_excel",
                        match_key=pinv.invoice_number or sinv.invoice_number or "supplier_total",
                        status=status,
                        discrepancies_json=json.dumps(diffs),
                    )
                    db.add(rec)
                    results.append(rec)

    db.flush()
    _ = doc_map
    return results

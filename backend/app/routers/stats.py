from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database import (
    CrossVerificationResult,
    Document,
    ExtractedInvoice,
    ValidationErrorRecord,
    get_db,
)
from app.schemas import DashboardStatsOut
from app.services.security import verify_api_key

router = APIRouter(prefix="/api/stats", tags=["stats"], dependencies=[Depends(verify_api_key)])


@router.get("", response_model=DashboardStatsOut)
def get_dashboard_stats(db: Session = Depends(get_db)) -> DashboardStatsOut:
    docs = db.query(Document).all()
    total = len(docs)
    counts = {"queued": 0, "processing": 0, "completed": 0, "needs_review": 0, "failed": 0}
    pages = 0
    timings = []
    for d in docs:
        counts[d.status] = counts.get(d.status, 0) + 1
        pages += d.page_count or 0
        if d.processing_ms is not None:
            timings.append(d.processing_ms)

    inv_count = db.query(func.count(ExtractedInvoice.id)).scalar() or 0
    err_count = (
        db.query(func.count(ValidationErrorRecord.id))
        .filter(ValidationErrorRecord.resolved == False)  # noqa: E712
        .scalar()
        or 0
    )
    cv_mismatches = (
        db.query(func.count(CrossVerificationResult.id))
        .filter(CrossVerificationResult.status.in_(["mismatch", "missing_counterpart"]))
        .scalar()
        or 0
    )

    avg_ms = round(sum(timings) / len(timings), 1) if timings else None

    return DashboardStatsOut(
        total_documents=total,
        queued=counts["queued"],
        processing=counts["processing"],
        completed=counts["completed"],
        needs_review=counts["needs_review"],
        failed=counts["failed"],
        total_pages_processed=pages,
        total_invoices_extracted=inv_count,
        unresolved_validation_errors=err_count,
        cross_verification_mismatches=cv_mismatches,
        avg_processing_ms=avg_ms,
    )

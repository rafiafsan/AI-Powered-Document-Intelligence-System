from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database import CrossVerificationResult, Document, get_db
from app.routers.serializers import serialize_cross_verification
from app.schemas import CrossVerificationOut
from app.services.security import verify_api_key
from app.services.validator import run_cross_verification

router = APIRouter(prefix="/api/cross-verify", tags=["cross-verification"], dependencies=[Depends(verify_api_key)])


def _filename_map(db: Session, rows: List[CrossVerificationResult]) -> dict[str, str]:
    ids = {r.source_document_id for r in rows} | {r.target_document_id for r in rows}
    if not ids:
        return {}
    return {d.id: d.filename for d in db.query(Document).filter(Document.id.in_(list(ids))).all()}


@router.post("/run", response_model=List[CrossVerificationOut])
def trigger_cross_verification(db: Session = Depends(get_db)) -> List[CrossVerificationOut]:
    rows = run_cross_verification(db)
    db.commit()
    fmap = _filename_map(db, rows)
    return [serialize_cross_verification(r, fmap) for r in rows]


@router.get("", response_model=List[CrossVerificationOut])
def list_cross_verifications(
    verification_type: Optional[str] = Query(default=None, pattern="^(pdf_pdf|pdf_excel)$"),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
) -> List[CrossVerificationOut]:
    q = db.query(CrossVerificationResult)
    if verification_type:
        q = q.filter(CrossVerificationResult.verification_type == verification_type)
    if status_filter:
        q = q.filter(CrossVerificationResult.status == status_filter)
    rows = q.order_by(CrossVerificationResult.created_at.desc()).all()
    fmap = _filename_map(db, rows)
    return [serialize_cross_verification(r, fmap) for r in rows]

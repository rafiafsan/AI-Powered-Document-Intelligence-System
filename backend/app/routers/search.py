from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.routers.serializers import serialize_document_summary
from app.schemas import SearchResponse, SearchResultItem
from app.services.search_engine import search_documents
from app.services.security import verify_api_key

router = APIRouter(prefix="/api/search", tags=["search"], dependencies=[Depends(verify_api_key)])


@router.get("", response_model=SearchResponse)
def search_docs(
    q: str = Query(default="", description="Search query for keyword or semantic search"),
    mode: str = Query(default="hybrid", pattern="^(keyword|semantic|hybrid)$"),
    status: Optional[str] = Query(default=None),
    file_type: Optional[str] = Query(default=None),
    supplier: Optional[str] = Query(default=None),
    needs_review: Optional[bool] = Query(default=None),
    date_from: Optional[str] = Query(default=None),
    date_to: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> SearchResponse:
    matches = search_documents(
        db=db,
        query=q,
        mode=mode,
        status=status,
        file_type=file_type,
        supplier=supplier,
        needs_review=needs_review,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
    )
    return SearchResponse(
        query=q,
        mode=mode,
        total=len(matches),
        results=[
            SearchResultItem(
                document=serialize_document_summary(doc),
                score=score,
                match_reason=reason,
                snippet=snippet,
            )
            for doc, score, reason, snippet in matches
        ],
    )

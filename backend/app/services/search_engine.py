from __future__ import annotations

import json
import re
from typing import Dict, List, Optional, Tuple

import numpy as np
from sklearn.feature_extraction.text import HashingVectorizer
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import settings
from app.database import Document, DocumentEmbedding, ExtractedInvoice

EMBEDDING_DIM = 256
_WORD_VEC = HashingVectorizer(n_features=2048, ngram_range=(1, 2), analyzer="word", alternate_sign=False)
_CHAR_VEC = HashingVectorizer(n_features=2048, ngram_range=(3, 5), analyzer="char_wb", alternate_sign=False)

# Fixed deterministic projection matrices so single-document embeddings remain invariant across updates
_RNG = np.random.default_rng(seed=42026)
_PROJ_WORD = _RNG.normal(0.0, 1.0 / np.sqrt(EMBEDDING_DIM), size=(2048, EMBEDDING_DIM)).astype(np.float32)
_PROJ_CHAR = _RNG.normal(0.0, 1.0 / np.sqrt(EMBEDDING_DIM), size=(2048, EMBEDDING_DIM)).astype(np.float32)


def compute_embedding(text_input: str) -> List[float]:
    """Compute a normalized 256-d dense semantic embedding combining word and subword features."""
    clean = (text_input or "").strip()
    if not clean:
        return [0.0] * EMBEDDING_DIM

    # Cap length for speed on 1000-page PDFs (use summary + head/tail slice)
    if len(clean) > 60_000:
        clean = clean[:30_000] + "\n" + clean[-30_000:]

    w_sparse = _WORD_VEC.transform([clean])
    c_sparse = _CHAR_VEC.transform([clean])
    dense = (w_sparse @ _PROJ_WORD)[0] * 0.70 + (c_sparse @ _PROJ_CHAR)[0] * 0.30
    norm = float(np.linalg.norm(dense))
    if norm > 1e-9:
        dense = dense / norm
    return [round(float(x), 6) for x in dense.tolist()]


def build_embedding_text(doc: Document) -> str:
    parts = [doc.filename or ""]
    for inv in doc.invoices:
        parts.extend(
            [
                inv.invoice_number or "",
                inv.supplier_name or "",
                inv.customer_name or "",
                inv.currency or "",
                inv.invoice_date or "",
            ]
        )
        for li in inv.line_items:
            if li.description:
                parts.append(li.description)
    for page in doc.pages[:15]:
        if page.raw_text:
            parts.append(page.raw_text[:3000])
    if len(doc.pages) > 15:
        parts.append(doc.pages[-1].raw_text[:3000])
    return "\n".join(p for p in parts if p)


def upsert_document_embedding(db: Session, doc: Document) -> None:
    emb_text = build_embedding_text(doc)
    vec = compute_embedding(emb_text)
    vec_json = json.dumps(vec)
    existing = db.get(DocumentEmbedding, doc.id)
    if existing is None:
        db.add(
            DocumentEmbedding(
                document_id=doc.id,
                model_name="local-hash-subword-256d",
                vector_json=vec_json,
            )
        )
    else:
        existing.vector_json = vec_json
        existing.model_name = "local-hash-subword-256d"
    db.flush()


def _sanitize_fts_query(q: str) -> str:
    tokens = re.findall(r"[A-Za-z0-9_.\-]+", q)
    if not tokens:
        return ""
    return " OR ".join(f'"{t}"*' for t in tokens[:12])


def _extract_snippet(doc: Document, query: str) -> str:
    tokens = [t.lower() for t in re.findall(r"[A-Za-z0-9_.\-]+", query) if len(t) >= 2]
    for page in doc.pages[:25]:
        lines = page.raw_text.splitlines()
        for ln in lines:
            low = ln.lower()
            if any(tok in low for tok in tokens):
                return ln.strip()[:220]
    if doc.invoices:
        inv = doc.invoices[0]
        return f"Invoice {inv.invoice_number or 'N/A'} | {inv.supplier_name or 'Unknown Supplier'} | Total {inv.total or 'N/A'}"
    if doc.pages:
        return doc.pages[0].raw_text.strip()[:220]
    return ""


def search_documents(
    db: Session,
    query: str = "",
    mode: str = "hybrid",
    status: Optional[str] = None,
    file_type: Optional[str] = None,
    supplier: Optional[str] = None,
    needs_review: Optional[bool] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    limit: int = 50,
) -> List[Tuple[Document, float, str, str]]:
    """
    Search documents using SQL attribute filtering + FTS5 keyword search + cosine vector search.
    Returns list of (Document, score, match_reason, snippet).
    """
    q = db.query(Document)

    if status:
        q = q.filter(Document.status == status)
    if file_type:
        ext = file_type if file_type.startswith(".") else f".{file_type}"
        q = q.filter(Document.file_extension == ext.lower())

    if supplier or needs_review is not None or date_from or date_to:
        q = q.join(ExtractedInvoice, Document.id == ExtractedInvoice.document_id, isouter=True)
        if supplier:
            q = q.filter(ExtractedInvoice.supplier_name.ilike(f"%{supplier}%"))
        if needs_review is not None:
            q = q.filter(ExtractedInvoice.needs_review == needs_review)
        if date_from:
            q = q.filter(ExtractedInvoice.invoice_date >= date_from)
        if date_to:
            q = q.filter(ExtractedInvoice.invoice_date <= date_to)
        q = q.distinct()

    candidates = q.order_by(Document.uploaded_at.desc()).all()
    if not candidates:
        return []

    clean_query = (query or "").strip()
    if not clean_query:
        return [
            (doc, 1.0, "filter_match", _extract_snippet(doc, ""))
            for doc in candidates[:limit]
        ]

    candidate_ids = {d.id for d in candidates}
    doc_map = {d.id: d for d in candidates}

    # 1. Keyword FTS5 + substring scores
    keyword_scores: Dict[str, float] = {}
    if mode in ("keyword", "hybrid"):
        if settings.database_url.startswith("sqlite"):
            fts_expr = _sanitize_fts_query(clean_query)
            if fts_expr:
                try:
                    rows = db.execute(
                        text(
                            "SELECT document_id, bm25(documents_fts) AS rank "
                            "FROM documents_fts WHERE documents_fts MATCH :expr LIMIT 200"
                        ),
                        {"expr": fts_expr},
                    ).fetchall()
                    for doc_id, rank in rows:
                        if doc_id in candidate_ids:
                            # bm25 in SQLite is negative (closer to -inf is better)
                            score = 1.0 / (1.0 + max(0.0, 10.0 + float(rank)))
                            keyword_scores[doc_id] = max(keyword_scores.get(doc_id, 0.0), round(min(1.0, score * 1.4), 4))
                except Exception:
                    pass

        # Exact substring bonus on filename / invoice_number / supplier
        q_low = clean_query.lower()
        for doc in candidates:
            hay = [doc.filename.lower()]
            for inv in doc.invoices:
                if inv.invoice_number:
                    hay.append(inv.invoice_number.lower())
                if inv.supplier_name:
                    hay.append(inv.supplier_name.lower())
                if inv.customer_name:
                    hay.append(inv.customer_name.lower())
            if any(q_low in h for h in hay):
                keyword_scores[doc.id] = max(keyword_scores.get(doc.id, 0.0), 0.95)
            elif any(tok in " ".join(hay) for tok in q_low.split()):
                keyword_scores[doc.id] = max(keyword_scores.get(doc.id, 0.0), 0.72)

    # 2. Semantic cosine similarity scores
    semantic_scores: Dict[str, float] = {}
    if mode in ("semantic", "hybrid"):
        q_vec = np.array(compute_embedding(clean_query), dtype=np.float32)
        q_norm = float(np.linalg.norm(q_vec))
        if q_norm > 1e-9:
            emb_rows = (
                db.query(DocumentEmbedding)
                .filter(DocumentEmbedding.document_id.in_(list(candidate_ids)))
                .all()
            )
            for emb in emb_rows:
                try:
                    d_vec = np.array(json.loads(emb.vector_json), dtype=np.float32)
                    sim = float(np.dot(q_vec, d_vec))
                    if sim > 0.05:
                        semantic_scores[emb.document_id] = round(min(1.0, max(0.0, sim)), 4)
                except Exception:
                    continue

    scored: List[Tuple[Document, float, str, str]] = []
    for doc_id in candidate_ids:
        kw = keyword_scores.get(doc_id, 0.0)
        sem = semantic_scores.get(doc_id, 0.0)
        if mode == "keyword":
            final_score = kw
            reason = "keyword_fts"
        elif mode == "semantic":
            final_score = sem
            reason = "semantic_vector"
        else:
            final_score = round(0.55 * kw + 0.45 * sem, 4)
            reason = "hybrid_fts_vector" if kw > 0 and sem > 0 else ("keyword_fts" if kw > 0 else "semantic_vector")

        if final_score > 0.08:
            doc = doc_map[doc_id]
            scored.append((doc, final_score, reason, _extract_snippet(doc, clean_query)))

    scored.sort(key=lambda item: item[1], reverse=True)
    return scored[:limit]

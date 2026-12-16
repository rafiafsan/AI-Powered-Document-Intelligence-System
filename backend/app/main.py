from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.database import init_db
from app.routers import cross_verify, documents, search, stats
from app.services.worker_queue import worker_pool


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    settings.upload_path.mkdir(parents=True, exist_ok=True)
    worker_pool.recover_pending_jobs()
    yield
    worker_pool.shutdown()


app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    description="AI-Powered Document Intelligence, OCR, Validation, Cross-Verification & Semantic Search API",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(documents.router)
app.include_router(search.router)
app.include_router(cross_verify.router)
app.include_router(stats.router)


@app.get("/api/health")
def health_check() -> dict[str, str]:
    return {"status": "ok", "service": settings.app_name, "llm_provider": settings.llm_provider}

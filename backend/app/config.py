from __future__ import annotations

import os
from pathlib import Path
from typing import List, Optional
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR.parent / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "DocuPulse AI Document Intelligence"
    app_env: str = "development"
    api_host: str = "0.0.0.0"
    api_port: int = 8000

    max_upload_mb: int = 100
    max_files_per_upload: int = 50
    worker_concurrency: int = 4

    database_url: str = f"sqlite:///{(BASE_DIR / 'data' / 'docupulse.db').as_posix()}"
    upload_dir: str = str(BASE_DIR / "uploads")
    redis_url: Optional[str] = None

    llm_provider: str = "hybrid_local"  # hybrid_local | openai | gemini
    openai_api_key: Optional[str] = None
    openai_model: str = "gpt-4o-mini"
    gemini_api_key: Optional[str] = None
    gemini_model: str = "gemini-2.5-flash"

    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000"
    api_key_required: bool = False
    api_key: Optional[str] = None

    amount_tolerance: float = 0.02
    ocr_dpi: int = 200
    pdf_page_batch_size: int = 50

    @property
    def cors_origin_list(self) -> List[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def upload_path(self) -> Path:
        p = Path(self.upload_dir)
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def data_path(self) -> Path:
        p = BASE_DIR / "data"
        p.mkdir(parents=True, exist_ok=True)
        return p


settings = Settings()

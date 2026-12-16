from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Optional, Tuple

from fastapi import Header, HTTPException, status

from app.config import settings

ALLOWED_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png", ".tif", ".tiff", ".xlsx", ".xls", ".csv"}

EXTENSION_MIME_MAP = {
    ".pdf": "application/pdf",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".xls": "application/vnd.ms-excel",
    ".csv": "text/csv",
}

DANGEROUS_SIGNATURES = (
    b"MZ",            # Windows PE executable
    b"\x7fELF",       # Linux ELF binary
    b"<script",       # Embedded script
    b"<!DOCTYPE html",
)


def sanitize_filename(filename: str) -> str:
    """Strip directory components and dangerous characters from uploaded filenames."""
    base = Path(filename or "unnamed").name
    cleaned = re.sub(r"[^A-Za-z0-9._\- ]+", "_", base).strip(" .")
    return cleaned or "unnamed_document"


def compute_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def check_magic_signature(ext: str, header: bytes) -> Tuple[bool, str]:
    """Verify binary header matches the declared extension where applicable."""
    ext = ext.lower()
    if ext == ".pdf":
        return (header.startswith(b"%PDF"), "Expected %PDF header")
    if ext in {".jpg", ".jpeg"}:
        return (header.startswith(b"\xff\xd8\xff"), "Expected JPEG SOI bytes")
    if ext == ".png":
        return (header.startswith(b"\x89PNG\r\n\x1a\n"), "Expected PNG signature")
    if ext in {".tif", ".tiff"}:
        return (header.startswith(b"II*\x00") or header.startswith(b"MM\x00*"), "Expected TIFF header")
    if ext == ".xlsx":
        return (header.startswith(b"PK\x03\x04"), "Expected ZIP/OOXML header")
    if ext == ".xls":
        return (header.startswith(b"\xd0\xcf\x11\xe0"), "Expected OLE2 XLS header")
    if ext == ".csv":
        return (b"\x00" not in header[:512], "Unexpected NUL byte in CSV")
    return (False, f"Unsupported extension {ext}")


def validate_upload(filename: str, content: bytes) -> Tuple[str, str, str]:
    """
    Validate extension, size limit, and block executable payloads.
    Returns (safe_filename, extension, mime_type).
    Malformed files with allowed extensions are permitted into the worker queue
    so the processor can record structured failure diagnostics and allow retry.
    """
    safe_name = sanitize_filename(filename)
    ext = Path(safe_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ValueError(f"Unsupported file extension '{ext}'. Allowed: {sorted(ALLOWED_EXTENSIONS)}")

    max_bytes = settings.max_upload_mb * 1024 * 1024
    if len(content) > max_bytes:
        raise ValueError(f"File exceeds maximum allowed size of {settings.max_upload_mb} MB")

    head_lower = content[:64].lstrip().lower()
    for sig in DANGEROUS_SIGNATURES:
        if content[:len(sig)] == sig or head_lower.startswith(sig.lower()):
            raise ValueError("Rejected file due to disallowed executable or HTML payload signature")

    mime_type = EXTENSION_MIME_MAP.get(ext, "application/octet-stream")
    return safe_name, ext, mime_type


def safe_storage_path(doc_id: str, ext: str) -> Path:
    target = (settings.upload_path / f"{doc_id}{ext}").resolve()
    root = settings.upload_path.resolve()
    if root not in target.parents:
        raise ValueError("Invalid storage path resolved outside upload root")
    return target


async def verify_api_key(x_api_key: Optional[str] = Header(default=None)) -> None:
    if not settings.api_key_required:
        return
    if not settings.api_key or x_api_key != settings.api_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-API-Key header",
        )

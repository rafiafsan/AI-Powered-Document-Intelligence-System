from __future__ import annotations

import csv
import io
import logging
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import chardet
import cv2
import numpy as np
import openpyxl
import pandas as pd
import pymupdf as fitz  # PyMuPDF
from PIL import Image, ImageSequence, UnidentifiedImageError

from app.config import settings

logger = logging.getLogger(__name__)


class DocumentProcessingError(Exception):
    """Raised when a document is corrupted, encrypted, empty, or unreadable."""


@dataclass
class ProcessedPage:
    page_number: int
    extraction_method: str  # digital_pdf | ocr | spreadsheet
    raw_text: str
    ocr_confidence: Optional[float] = None
    sheet_name: Optional[str] = None
    structured_rows: List[Dict[str, Any]] = field(default_factory=list)


@dataclass
class ProcessedDocument:
    page_count: int
    pages: List[ProcessedPage]
    avg_ocr_confidence: Optional[float] = None


_ocr_lock = threading.Lock()
_ocr_engine: Any = None


def _get_ocr_engine() -> Any:
    global _ocr_engine
    if _ocr_engine is None:
        with _ocr_lock:
            if _ocr_engine is None:
                from rapidocr_onnxruntime import RapidOCR

                _ocr_engine = RapidOCR()
    return _ocr_engine


def _estimate_skew_angle(gray: np.ndarray) -> float:
    """Estimate skew angle in degrees (-15..15) using foreground pixel minAreaRect."""
    try:
        blur = cv2.GaussianBlur(gray, (5, 5), 0)
        _, thresh = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
        # Dilate horizontally to connect characters into text lines
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (25, 3))
        dilated = cv2.dilate(thresh, kernel, iterations=1)
        coords = np.column_stack(np.where(dilated > 0))
        if len(coords) < 200:
            return 0.0
        # coords are (y, x); minAreaRect expects (x, y)
        xy = coords[:, ::-1].astype(np.float32)
        rect = cv2.minAreaRect(xy)
        angle = rect[-1]
        if angle < -45:
            angle = 90 + angle
        elif angle > 45:
            angle = angle - 90
        if 0.6 <= abs(angle) <= 15.0:
            return float(angle)
    except Exception:
        pass
    return 0.0


def _rotate_image(img: np.ndarray, angle: float) -> np.ndarray:
    h, w = img.shape[:2]
    center = (w // 2, h // 2)
    mat = cv2.getRotationMatrix2D(center, angle, 1.0)
    return cv2.warpAffine(
        img,
        mat,
        (w, h),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_REPLICATE,
    )


def preprocess_image_for_ocr(bgr: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """
    Enhance noisy, blurry, faded, or skewed document images for OCR.
    Returns (enhanced_bgr, adaptive_binary_bgr).
    """
    h, w = bgr.shape[:2]
    if w < 1200:
        scale = min(2.5, 1400.0 / max(w, 1))
        bgr = cv2.resize(bgr, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_CUBIC)

    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY) if len(bgr.shape) == 3 else bgr

    # Mild denoise preserves thin digits and decimal points
    denoised = cv2.fastNlMeansDenoising(gray, None, h=8, templateWindowSize=7, searchWindowSize=21)

    # Local contrast normalization for faded scans or uneven shadows
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    enhanced = clahe.apply(denoised)

    # Deskew if rotated
    skew = _estimate_skew_angle(enhanced)
    if abs(skew) >= 0.6:
        enhanced = _rotate_image(enhanced, skew)

    # Secondary high-contrast binarized version for severely degraded scans
    binary = cv2.adaptiveThreshold(
        enhanced,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY,
        31,
        11,
    )
    return cv2.cvtColor(enhanced, cv2.COLOR_GRAY2BGR), cv2.cvtColor(binary, cv2.COLOR_GRAY2BGR)


def _reconstruct_ocr_lines(results: List[Any]) -> Tuple[str, Optional[float]]:
    """Sort RapidOCR bounding boxes into visual reading lines and compute mean confidence."""
    if not results:
        return "", None

    items = []
    heights = []
    confs = []
    for entry in results:
        if not entry or len(entry) < 3:
            continue
        box, text, conf = entry[0], str(entry[1]).strip(), float(entry[2])
        if not text:
            continue
        xs = [pt[0] for pt in box]
        ys = [pt[1] for pt in box]
        y_center = sum(ys) / 4.0
        x_min = min(xs)
        x_max = max(xs)
        height = max(ys) - min(ys)
        heights.append(height)
        confs.append(conf)
        items.append((y_center, x_min, x_max, text))

    if not items:
        return "", None

    median_h = float(np.median(heights)) if heights else 16.0
    line_tol = max(8.0, 0.55 * median_h)

    items.sort(key=lambda t: (t[0], t[1]))
    lines: List[List[Tuple[float, float, float, str]]] = []
    for item in items:
        if not lines:
            lines.append([item])
            continue
        current_line_y = sum(x[0] for x in lines[-1]) / len(lines[-1])
        if abs(item[0] - current_line_y) <= line_tol:
            lines[-1].append(item)
        else:
            lines.append([item])

    rendered_lines = []
    for line in lines:
        line.sort(key=lambda t: t[1])
        parts = [line[0][3]]
        prev_x_max = line[0][2]
        for _, x_min, x_max, text in line[1:]:
            gap = x_min - prev_x_max
            sep = "   " if gap > median_h * 1.4 else " "
            parts.append(sep + text)
            prev_x_max = max(prev_x_max, x_max)
        rendered_lines.append("".join(parts))

    avg_conf = round(sum(confs) / len(confs), 4) if confs else None
    return "\n".join(rendered_lines), avg_conf


def run_ocr_on_bgr(bgr: np.ndarray) -> Tuple[str, Optional[float]]:
    """Run preprocessing + RapidOCR with fallback binarized pass on poor-quality images."""
    enhanced_bgr, binary_bgr = preprocess_image_for_ocr(bgr)
    engine = _get_ocr_engine()

    with _ocr_lock:
        res1, _ = engine(enhanced_bgr)
    text1, conf1 = _reconstruct_ocr_lines(res1 or [])

    # Try adaptive binary variant if primary pass found little text or low confidence
    if len(text1.strip()) < 30 or (conf1 is not None and conf1 < 0.72):
        with _ocr_lock:
            res2, _ = engine(binary_bgr)
        text2, conf2 = _reconstruct_ocr_lines(res2 or [])
        score1 = (conf1 or 0.0) * max(len(text1.strip()), 1)
        score2 = (conf2 or 0.0) * max(len(text2.strip()), 1)
        if score2 > score1 * 1.1:
            return text2, conf2

    return text1, conf1


def _process_pdf(
    file_path: Path,
    progress_callback: Optional[Callable[[int, int], None]] = None,
) -> ProcessedDocument:
    try:
        doc = fitz.open(str(file_path))
    except Exception as exc:
        raise DocumentProcessingError(f"Corrupted or unreadable PDF: {exc}") from exc

    try:
        if doc.is_encrypted and not doc.authenticate(""):
            raise DocumentProcessingError("PDF is password-protected and cannot be decrypted")

        total_pages = len(doc)
        if total_pages == 0:
            raise DocumentProcessingError("PDF contains zero pages")

        pages: List[ProcessedPage] = []
        ocr_confs: List[float] = []
        zoom = settings.ocr_dpi / 72.0
        matrix = fitz.Matrix(zoom, zoom)

        for idx in range(total_pages):
            page = doc[idx]
            raw_text = (page.get_text("text", sort=True) or "").strip()

            if len(raw_text) >= 25:
                pages.append(
                    ProcessedPage(
                        page_number=idx + 1,
                        extraction_method="digital_pdf",
                        raw_text=raw_text,
                        ocr_confidence=None,
                    )
                )
            else:
                # Scanned or raster-only PDF page -> render to image & OCR
                pix = page.get_pixmap(matrix=matrix, alpha=False)
                img_np = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
                bgr = cv2.cvtColor(img_np, cv2.COLOR_RGB2BGR) if pix.n == 3 else cv2.cvtColor(img_np, cv2.COLOR_GRAY2BGR)
                ocr_text, conf = run_ocr_on_bgr(bgr)
                if conf is not None:
                    ocr_confs.append(conf)
                combined_text = ocr_text if ocr_text else raw_text
                pages.append(
                    ProcessedPage(
                        page_number=idx + 1,
                        extraction_method="ocr",
                        raw_text=combined_text,
                        ocr_confidence=conf,
                    )
                )

            if progress_callback and ((idx + 1) % 10 == 0 or idx + 1 == total_pages):
                progress_callback(idx + 1, total_pages)

        avg_conf = round(sum(ocr_confs) / len(ocr_confs), 4) if ocr_confs else None
        return ProcessedDocument(page_count=total_pages, pages=pages, avg_ocr_confidence=avg_conf)
    finally:
        doc.close()


def _process_image(
    file_path: Path,
    progress_callback: Optional[Callable[[int, int], None]] = None,
) -> ProcessedDocument:
    try:
        with Image.open(file_path) as img:
            frames: List[ProcessedPage] = []
            confs: List[float] = []
            # Count frames safely (multi-page TIFF support)
            total_frames = getattr(img, "n_frames", 1)
            for idx, frame in enumerate(ImageSequence.Iterator(img)):
                rgb = frame.convert("RGB")
                bgr = cv2.cvtColor(np.array(rgb), cv2.COLOR_RGB2BGR)
                text, conf = run_ocr_on_bgr(bgr)
                if conf is not None:
                    confs.append(conf)
                frames.append(
                    ProcessedPage(
                        page_number=idx + 1,
                        extraction_method="ocr",
                        raw_text=text,
                        ocr_confidence=conf,
                    )
                )
                if progress_callback:
                    progress_callback(idx + 1, total_frames)

            if not frames:
                raise DocumentProcessingError("Image contains no readable frames")
            avg_conf = round(sum(confs) / len(confs), 4) if confs else None
            return ProcessedDocument(page_count=len(frames), pages=frames, avg_ocr_confidence=avg_conf)
    except UnidentifiedImageError as exc:
        raise DocumentProcessingError(f"Corrupted or invalid image file: {exc}") from exc
    except DocumentProcessingError:
        raise
    except Exception as exc:
        raise DocumentProcessingError(f"Image processing failed: {exc}") from exc


def _df_to_sheet_page(df: pd.DataFrame, page_num: int, sheet_name: str) -> ProcessedPage:
    # Drop completely empty rows/columns
    df = df.dropna(how="all").dropna(axis=1, how="all")
    if df.empty:
        return ProcessedPage(
            page_number=page_num,
            sheet_name=sheet_name,
            extraction_method="spreadsheet",
            raw_text="",
            structured_rows=[],
        )

    df.columns = [str(c).strip() if c is not None else f"col_{i}" for i, c in enumerate(df.columns)]
    records: List[Dict[str, Any]] = []
    lines = [f"[Sheet: {sheet_name}]", " | ".join(df.columns)]
    for _, row in df.iterrows():
        rec: Dict[str, Any] = {}
        row_strs: List[str] = []
        for col in df.columns:
            val = row[col]
            if pd.isna(val):
                rec[col] = None
                row_strs.append("")
            else:
                if hasattr(val, "isoformat"):
                    val_out = val.isoformat()[:10]
                else:
                    val_out = val
                rec[col] = val_out
                row_strs.append(str(val_out).strip())
        if any(v not in (None, "") for v in rec.values()):
            records.append(rec)
            lines.append(" | ".join(row_strs))

    return ProcessedPage(
        page_number=page_num,
        sheet_name=sheet_name,
        extraction_method="spreadsheet",
        raw_text="\n".join(lines),
        structured_rows=records,
    )


def _process_spreadsheet(
    file_path: Path,
    ext: str,
    progress_callback: Optional[Callable[[int, int], None]] = None,
) -> ProcessedDocument:
    ext = ext.lower()
    pages: List[ProcessedPage] = []

    try:
        if ext == ".xlsx":
            wb = openpyxl.load_workbook(str(file_path), read_only=True, data_only=True)
            try:
                sheet_names = wb.sheetnames
                if not sheet_names:
                    raise DocumentProcessingError("XLSX workbook contains no sheets")
                for idx, sname in enumerate(sheet_names):
                    ws = wb[sname]
                    rows_iter = ws.iter_rows(values_only=True)
                    raw_rows = list(rows_iter)
                    if not raw_rows:
                        df = pd.DataFrame()
                    else:
                        # Find first non-empty row as header
                        header_idx = 0
                        for r_i, r in enumerate(raw_rows):
                            if any(cell is not None and str(cell).strip() != "" for cell in r):
                                header_idx = r_i
                                break
                        headers = [
                            str(h).strip() if h is not None and str(h).strip() != "" else f"col_{c_i}"
                            for c_i, h in enumerate(raw_rows[header_idx])
                        ]
                        data_rows = raw_rows[header_idx + 1 :]
                        df = pd.DataFrame(data_rows, columns=headers)
                    pages.append(_df_to_sheet_page(df, idx + 1, sname))
                    if progress_callback:
                        progress_callback(idx + 1, len(sheet_names))
            finally:
                wb.close()

        elif ext == ".xls":
            xls = pd.ExcelFile(str(file_path), engine="xlrd")
            sheet_names = xls.sheet_names
            if not sheet_names:
                raise DocumentProcessingError("XLS workbook contains no sheets")
            for idx, sname in enumerate(sheet_names):
                df = xls.parse(sname)
                pages.append(_df_to_sheet_page(df, idx + 1, str(sname)))
                if progress_callback:
                    progress_callback(idx + 1, len(sheet_names))

        elif ext == ".csv":
            raw_bytes = file_path.read_bytes()
            if not raw_bytes.strip():
                raise DocumentProcessingError("CSV file is empty")
            detected = chardet.detect(raw_bytes[:65536])
            encoding = detected.get("encoding") or "utf-8"
            decoded = None
            for enc in [encoding, "utf-8-sig", "utf-8", "cp1252", "latin-1"]:
                try:
                    decoded = raw_bytes.decode(enc)
                    break
                except UnicodeDecodeError:
                    continue
            if decoded is None:
                raise DocumentProcessingError("Unable to decode CSV character encoding")

            sample = decoded[:4096]
            delimiter = ","
            try:
                dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
                delimiter = dialect.delimiter
            except csv.Error:
                pass

            df = pd.read_csv(io.StringIO(decoded), sep=delimiter)
            pages.append(_df_to_sheet_page(df, 1, "CSV"))
            if progress_callback:
                progress_callback(1, 1)
        else:
            raise DocumentProcessingError(f"Unsupported spreadsheet extension: {ext}")

        if not any(p.raw_text.strip() or p.structured_rows for p in pages):
            raise DocumentProcessingError("Spreadsheet contains no tabular data")

        return ProcessedDocument(page_count=len(pages), pages=pages, avg_ocr_confidence=None)
    except DocumentProcessingError:
        raise
    except Exception as exc:
        raise DocumentProcessingError(f"Corrupted or unreadable spreadsheet ({ext}): {exc}") from exc


def process_document_file(
    file_path: Path,
    ext: str,
    progress_callback: Optional[Callable[[int, int], None]] = None,
) -> ProcessedDocument:
    """Dispatch document file to the appropriate PDF, OCR image, or spreadsheet pipeline."""
    if not file_path.exists() or file_path.stat().st_size == 0:
        raise DocumentProcessingError("Document file is missing or empty (0 bytes)")

    ext = ext.lower()
    if ext == ".pdf":
        return _process_pdf(file_path, progress_callback=progress_callback)
    if ext in {".jpg", ".jpeg", ".png", ".tif", ".tiff"}:
        return _process_image(file_path, progress_callback=progress_callback)
    if ext in {".xlsx", ".xls", ".csv"}:
        return _process_spreadsheet(file_path, ext, progress_callback=progress_callback)
    raise DocumentProcessingError(f"Unsupported file extension: {ext}")

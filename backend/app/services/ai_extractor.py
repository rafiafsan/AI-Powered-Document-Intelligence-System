from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import httpx
from dateutil import parser as date_parser

from app.config import settings
from app.services.document_processor import ProcessedDocument, ProcessedPage

logger = logging.getLogger(__name__)

EXTRACTION_SYSTEM_PROMPT = """You are a precision financial document extraction AI.
Extract structured invoice/receipt information from the provided document text.
CRITICAL RULES:
1. Return ONLY valid JSON matching the exact schema below.
2. NEVER invent, guess, or extrapolate missing values. If a field is absent or uncertain, return null.
3. Normalize invoice_date to ISO format YYYY-MM-DD when clearly parseable; otherwise return null.
4. Return numeric values (subtotal, tax, total, quantity, unit_price, line_total) as plain numbers (no currency symbols or commas), or null if absent.
5. Normalize currency to a 3-letter ISO 4217 code (e.g., USD, EUR, GBP, CAD, AUD, INR, BDT) when identifiable; otherwise null.
6. Provide per-field confidence scores between 0.0 and 1.0 in confidence_scores.

Schema:
{
  "invoice_number": string | null,
  "invoice_date": string | null,
  "supplier_name": string | null,
  "customer_name": string | null,
  "subtotal": number | null,
  "tax": number | null,
  "total": number | null,
  "currency": string | null,
  "line_items": [
    {
      "description": string | null,
      "quantity": number | null,
      "unit_price": number | null,
      "line_total": number | null
    }
  ],
  "confidence_scores": {
    "invoice_number": number,
    "invoice_date": number,
    "supplier_name": number,
    "customer_name": number,
    "subtotal": number,
    "tax": number,
    "total": number,
    "currency": number,
    "line_items": number
  }
}"""

EXTRACTION_USER_PROMPT_TEMPLATE = """Document filename: {filename}
Page range: {page_start}-{page_end}
Extraction method: {method}

--- DOCUMENT TEXT ---
{text}
--- END DOCUMENT TEXT ---"""


@dataclass
class ExtractedLineItemData:
    line_index: int
    description: Optional[str] = None
    quantity: Optional[float] = None
    unit_price: Optional[float] = None
    line_total: Optional[float] = None


@dataclass
class ExtractedInvoiceData:
    record_index: int = 0
    source_page_start: Optional[int] = None
    source_page_end: Optional[int] = None
    invoice_number: Optional[str] = None
    invoice_date: Optional[str] = None
    supplier_name: Optional[str] = None
    customer_name: Optional[str] = None
    subtotal: Optional[float] = None
    tax: Optional[float] = None
    total: Optional[float] = None
    currency: Optional[str] = None
    extraction_source: str = "hybrid_local"
    confidence_json: Dict[str, float] = field(default_factory=dict)
    raw_ai_json: Dict[str, Any] = field(default_factory=dict)
    line_items: List[ExtractedLineItemData] = field(default_factory=list)


CURRENCY_SYMBOL_MAP = {
    "$": "USD",
    "US$": "USD",
    "USD": "USD",
    "€": "EUR",
    "EUR": "EUR",
    "£": "GBP",
    "GBP": "GBP",
    "¥": "JPY",
    "JPY": "JPY",
    "₹": "INR",
    "INR": "INR",
    "৳": "BDT",
    "BDT": "BDT",
    "C$": "CAD",
    "CAD": "CAD",
    "A$": "AUD",
    "AUD": "AUD",
    "CHF": "CHF",
}

GENERIC_HEADER_TOKENS = {
    "invoice",
    "tax invoice",
    "commercial invoice",
    "receipt",
    "bill",
    "statement",
    "page",
    "original",
    "copy",
    "confidential",
}


def parse_amount(raw: Any) -> Optional[float]:
    """Parse monetary or numeric strings safely; returns None rather than guessing."""
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        if raw != raw:  # NaN
            return None
        return round(float(raw), 4)
    s = str(raw).strip()
    if not s:
        return None
    # Strip common currency symbols and spaces
    s = re.sub(r"^(?:US\$|C\$|A\$|[$€£¥₹৳]|USD|EUR|GBP|CAD|AUD|INR|BDT|CHF)\s*", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\s*(?:USD|EUR|GBP|CAD|AUD|INR|BDT|CHF)$", "", s, flags=re.IGNORECASE)
    s = s.strip()
    negative = False
    if s.startswith("(") and s.endswith(")"):
        negative = True
        s = s[1:-1].strip()
    elif s.startswith("-"):
        negative = True
        s = s[1:].strip()

    # Handle EU decimal comma (e.g., 1.234,56 or 120,50) vs US comma thousands (1,234.56)
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        parts = s.split(",")
        if len(parts[-1]) == 2 and len(parts) == 2:
            s = s.replace(",", ".")
        else:
            s = s.replace(",", "")

    s = re.sub(r"[^\d.]", "", s)
    if not s or s.count(".") > 1:
        return None
    try:
        val = float(s)
        return round(-val if negative else val, 4)
    except ValueError:
        return None


def parse_date_iso(raw: Any) -> Optional[str]:
    """Parse date text into ISO YYYY-MM-DD, returning None if ambiguous/invalid."""
    if raw is None:
        return None
    s = str(raw).strip()
    if not s or len(s) < 6:
        return None
    # Reject strings that don't have at least a 2-digit year or month word
    if not re.search(r"\d{2,4}", s):
        return None
    try:
        # Prefer explicit ISO first
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
            datetime.strptime(s, "%Y-%m-%d")
            return s
        dt = date_parser.parse(s, fuzzy=False, dayfirst=False)
        if 1990 <= dt.year <= 2100:
            return dt.strftime("%Y-%m-%d")
    except Exception:
        try:
            dt = date_parser.parse(s, fuzzy=True, dayfirst=False)
            if 1990 <= dt.year <= 2100:
                return dt.strftime("%Y-%m-%d")
        except Exception:
            return None
    return None


def detect_currency(text: str) -> Tuple[Optional[str], float]:
    """Detect currency code from ISO codes or currency symbols."""
    iso_match = re.search(r"\b(USD|EUR|GBP|CAD|AUD|INR|BDT|JPY|CHF)\b", text)
    if iso_match:
        return iso_match.group(1).upper(), 0.92
    for sym in ("US$", "C$", "A$", "$", "€", "£", "¥", "₹", "৳"):
        if sym in text:
            return CURRENCY_SYMBOL_MAP[sym], 0.85 if sym != "$" else 0.78
    return None, 0.0


def _extract_invoice_number(text: str) -> Tuple[Optional[str], float]:
    patterns = [
        r"(?:Tax\s+)?Invo?ice\s*(?:Number|No\.?|Num|#)\s*[:#\-]?\s*([A-Z0-9][A-Z0-9\-_/]{2,30})",
        r"\bInv(?:oice)?\s*#\s*[:\-]?\s*([A-Z0-9][A-Z0-9\-_/]{2,30})",
        r"\bReceipt\s*(?:No\.?|Number|#)\s*[:\-]?\s*([A-Z0-9][A-Z0-9\-_/]{2,30})",
        r"\bDocument\s*(?:No\.?|ID|#)\s*[:\-]?\s*([A-Z0-9][A-Z0-9\-_/]{2,30})",
    ]
    blacklist = {"DATE", "TOTAL", "PAGE", "AMOUNT", "NUMBER", "SUBTOTAL", "TAX", "DUE"}
    for idx, pat in enumerate(patterns):
        for m in re.finditer(pat, text, flags=re.IGNORECASE):
            cand = m.group(1).strip().strip(".,;:")
            if cand.upper() in blacklist:
                continue
            if any(ch.isdigit() for ch in cand):
                conf = 0.94 if idx == 0 else 0.86
                return cand, conf
    return None, 0.0


def _extract_invoice_date(text: str) -> Tuple[Optional[str], float]:
    labeled_patterns = [
        r"(?:Invo?ice\s*Date|Date\s*of\s*Issue|Issue\s*Date|Dated|Bill\s*Date|Receipt\s*Date)\s*[:\-]?\s*([A-Za-z0-9,/\-\s]{6,25})",
        r"(?:^|\n)\s*Date\s*[:\-]\s*([A-Za-z0-9,/\-\s]{6,25})",
    ]
    for pat in labeled_patterns:
        for m in re.finditer(pat, text, flags=re.IGNORECASE):
            raw_cand = m.group(1).split("\n")[0].split("  ")[0].strip()
            # Stop before next label like "Due Date"
            raw_cand = re.split(r"\b(?:Due|Terms|Invoice|PO|Ref)\b", raw_cand, flags=re.IGNORECASE)[0].strip()
            iso = parse_date_iso(raw_cand)
            if iso:
                return iso, 0.92
    # Fallback: first explicit ISO or Month DD, YYYY date near top of document
    top_text = "\n".join(text.splitlines()[:25])
    for pat in (
        r"\b(\d{4}-\d{2}-\d{2})\b",
        r"\b([A-Za-z]{3,9}\s+\d{1,2},\s+\d{4})\b",
        r"\b(\d{1,2}[/-]\d{1,2}[/-]\d{4})\b",
    ):
        m = re.search(pat, top_text)
        if m:
            iso = parse_date_iso(m.group(1))
            if iso:
                return iso, 0.72
    return None, 0.0


def _clean_party_name(val: str) -> Optional[str]:
    val = re.sub(r"\s{2,}.*$", "", val).strip()
    val = val.strip(" :-|,.")
    if not val or len(val) < 2 or len(val) > 120:
        return None
    if val.lower() in GENERIC_HEADER_TOKENS:
        return None
    if re.fullmatch(r"[\d\W]+", val):
        return None
    return val


def _extract_parties(text: str) -> Tuple[Optional[str], float, Optional[str], float]:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    supplier: Optional[str] = None
    supplier_conf = 0.0
    customer: Optional[str] = None
    customer_conf = 0.0

    supplier_pats = [
        r"(?:Supplier|Vendor|Seller|From|Billed\s*By|Merchant|Issued\s*By)\s*[:\-]\s*(.+)",
    ]
    customer_pats = [
        r"(?:Customer|Client|Buyer|Bill\s*To|Billed\s*To|Sold\s*To|Ship\s*To|Recipient)\s*[:\-]\s*(.+)",
    ]

    for i, ln in enumerate(lines):
        if supplier is None:
            for pat in supplier_pats:
                m = re.match(pat, ln, flags=re.IGNORECASE)
                if m:
                    cand = _clean_party_name(m.group(1))
                    if cand:
                        supplier, supplier_conf = cand, 0.91
                        break
                    elif i + 1 < len(lines):
                        cand = _clean_party_name(lines[i + 1])
                        if cand:
                            supplier, supplier_conf = cand, 0.82
                            break
        if customer is None:
            for pat in customer_pats:
                m = re.match(pat, ln, flags=re.IGNORECASE)
                if m:
                    cand = _clean_party_name(m.group(1))
                    if cand:
                        customer, customer_conf = cand, 0.90
                        break
                    elif i + 1 < len(lines):
                        cand = _clean_party_name(lines[i + 1])
                        if cand:
                            customer, customer_conf = cand, 0.80
                            break

    # Letterhead heuristic for supplier if not explicitly labeled
    if supplier is None:
        for ln in lines[:6]:
            # Check left column before wide gap
            left = re.split(r"\s{3,}", ln)[0].strip()
            low = left.lower()
            if any(tok in low for tok in ("invoice", "receipt", "date", "page", "bill to", "customer", "tax id", "phone", "email", "http")):
                continue
            cand = _clean_party_name(left)
            if cand and re.search(r"[A-Za-z]{2,}", cand):
                supplier, supplier_conf = cand, 0.72
                break

    return supplier, supplier_conf, customer, customer_conf


def _extract_labeled_money(text: str, label_patterns: List[str]) -> Tuple[Optional[float], float]:
    amt_regex = r"([\-+]?\s*(?:US\$|C\$|A\$|[$€£¥₹৳]|USD|EUR|GBP|CAD|AUD|INR|BDT)?\s*\(?\d[\d,]*[.,]\d{2}\)?|\(?\d[\d,]*\)?)"
    lines = text.splitlines()
    # Search from bottom up since totals usually appear in summary footer
    for ln in reversed(lines):
        for pat in label_patterns:
            m = re.search(rf"{pat}\s*[:\-]?\s*{amt_regex}", ln, flags=re.IGNORECASE)
            if m:
                val = parse_amount(m.group(1))
                if val is not None:
                    return round(val, 2), 0.91
    return None, 0.0


def _extract_line_items_from_pages(pages: List[ProcessedPage]) -> Tuple[List[ExtractedLineItemData], float]:
    items: List[ExtractedLineItemData] = []
    # Pattern 1: Description | Qty | Unit Price | Line Total
    pat_4col = re.compile(
        r"^(?P<desc>[A-Za-z0-9][A-Za-z0-9\s\-_/,().&+#]{1,90}?)"
        r"(?:\s{2,}|\s*\|\s*)"
        r"(?P<qty>\d+(?:[.,]\d+)?)"
        r"(?:\s{2,}|\s*\|\s*|\s+)"
        r"(?:US\$|[$€£¥₹৳]|USD|EUR|GBP)?\s*(?P<unit>\d[\d,]*(?:[.,]\d{2,4})?)"
        r"(?:\s{2,}|\s*\|\s*|\s+)"
        r"(?:US\$|[$€£¥₹৳]|USD|EUR|GBP)?\s*(?P<total>\d[\d,]*(?:[.,]\d{2})?)\s*$"
    )
    # Pattern 2: Description   Qty x UnitPrice   Total  (or single spaces when columns aren't wide)
    pat_space = re.compile(
        r"^(?P<desc>[A-Za-z][A-Za-z0-9\s\-_/,().&+#]{2,70}?)\s+"
        r"(?P<qty>\d+(?:\.\d+)?)\s+"
        r"(?:[$€£¥₹৳])?(?P<unit>\d[\d,]*\.\d{2})\s+"
        r"(?:[$€£¥₹৳])?(?P<total>\d[\d,]*\.\d{2})\s*$"
    )
    # Pattern 3: OCR-merged whitespace between desc+qty or unit+total (e.g. "Package1 420.00 420.00" or "2 225.00450.00")
    pat_ocr_merged = re.compile(
        r"^(?P<desc>[A-Za-z][A-Za-z\s\-_/,().&+#]{2,70}?)\s*"
        r"(?P<qty>\d+(?:\.\d+)?)\s+"
        r"(?:[$€£¥₹৳])?(?P<unit>\d[\d,]*\.\d{2})\s*"
        r"(?:[$€£¥₹৳])?(?P<total>\d[\d,]*\.\d{2})\s*$"
    )

    skip_prefixes = (
        "description",
        "item",
        "subtotal",
        "sub total",
        "sub-total",
        "tax",
        "vat",
        "gst",
        "total",
        "grand total",
        "amount due",
        "balance due",
        "discount",
        "shipping",
        "page ",
        "invoice ",
    )

    for page in pages:
        for raw_ln in page.raw_text.splitlines():
            ln = raw_ln.strip()
            if not ln or len(ln) < 6:
                continue
            low = ln.lower()
            if low.startswith(skip_prefixes):
                continue

            m = pat_4col.match(ln) or pat_space.match(ln) or pat_ocr_merged.match(ln)
            if not m:
                continue

            desc = m.group("desc").strip(" |-")
            if desc.lower() in GENERIC_HEADER_TOKENS or desc.lower().startswith(skip_prefixes):
                continue

            qty = parse_amount(m.group("qty"))
            unit = parse_amount(m.group("unit"))
            line_total = parse_amount(m.group("total"))
            if line_total is None:
                continue

            items.append(
                ExtractedLineItemData(
                    line_index=len(items),
                    description=desc,
                    quantity=qty,
                    unit_price=unit,
                    line_total=round(line_total, 2),
                )
            )

    conf = 0.86 if items else 0.0
    return items, conf


def segment_pages_into_invoices(pages: List[ProcessedPage]) -> List[List[ProcessedPage]]:
    """
    Split a multi-page PDF into logical invoice groups so a 1000-page batch PDF
    containing multiple invoices is separated accurately, while multi-page single
    invoices remain grouped together.
    """
    if len(pages) <= 1:
        return [pages] if pages else []

    groups: List[List[ProcessedPage]] = []
    current_group: List[ProcessedPage] = []
    current_inv_num: Optional[str] = None

    for page in pages:
        inv_num, _ = _extract_invoice_number(page.raw_text[:2500])
        if not current_group:
            current_group = [page]
            current_inv_num = inv_num
        elif inv_num and current_inv_num and inv_num.upper() != current_inv_num.upper():
            groups.append(current_group)
            current_group = [page]
            current_inv_num = inv_num
        else:
            current_group.append(page)
            if inv_num and not current_inv_num:
                current_inv_num = inv_num

    if current_group:
        groups.append(current_group)

    return groups


def _extract_with_hybrid_local(
    pages: List[ProcessedPage],
    record_index: int = 0,
) -> ExtractedInvoiceData:
    if not pages:
        return ExtractedInvoiceData(record_index=record_index, extraction_source="hybrid_local")

    page_start = pages[0].page_number
    page_end = pages[-1].page_number

    # For very large multi-page invoices (e.g. 1000 pages), inspect head+tail pages for header/footer totals
    if len(pages) > 10:
        header_text = "\n".join(p.raw_text for p in pages[:3])
        footer_text = "\n".join(p.raw_text for p in pages[-3:])
        summary_text = header_text + "\n" + footer_text
    else:
        summary_text = "\n".join(p.raw_text for p in pages)

    inv_num, inv_num_conf = _extract_invoice_number(summary_text)
    inv_date, inv_date_conf = _extract_invoice_date(summary_text)
    supplier, sup_conf, customer, cust_conf = _extract_parties(summary_text)
    currency, cur_conf = detect_currency(summary_text)

    subtotal, sub_conf = _extract_labeled_money(
        summary_text,
        [r"\bSub[\s\-]?Total\b", r"\bNet\s*Amount\b", r"\bTaxable\s*Amount\b"],
    )
    tax, tax_conf = _extract_labeled_money(
        summary_text,
        [r"\b(?:Sales\s*)?Tax(?:\s*\([^)]+\))?\b", r"\bVAT(?:\s*\([^)]+\))?\b", r"\bGST(?:\s*\([^)]+\))?\b"],
    )
    total, tot_conf = _extract_labeled_money(
        summary_text,
        [
            r"\bGrand\s*Total\b",
            r"\bTotal\s*(?:Amount|Due|Payable)\b",
            r"\bAmount\s*Due\b",
            r"\bBalance\s*Due\b",
            r"(?<!Sub[\s\-])(?<!Sub)\bTotal\b",
        ],
    )

    line_items, items_conf = _extract_line_items_from_pages(pages)

    # Adjust confidence downward if source relied on noisy OCR
    ocr_confs = [p.ocr_confidence for p in pages if p.ocr_confidence is not None]
    ocr_factor = min(ocr_confs) if ocr_confs else 1.0
    if ocr_confs:
        inv_num_conf = round(inv_num_conf * ocr_factor, 3)
        inv_date_conf = round(inv_date_conf * ocr_factor, 3)
        sup_conf = round(sup_conf * ocr_factor, 3)
        cust_conf = round(cust_conf * ocr_factor, 3)
        sub_conf = round(sub_conf * ocr_factor, 3)
        tax_conf = round(tax_conf * ocr_factor, 3)
        tot_conf = round(tot_conf * ocr_factor, 3)
        items_conf = round(items_conf * ocr_factor, 3)

    conf_map = {
        "invoice_number": round(inv_num_conf, 3),
        "invoice_date": round(inv_date_conf, 3),
        "supplier_name": round(sup_conf, 3),
        "customer_name": round(cust_conf, 3),
        "subtotal": round(sub_conf, 3),
        "tax": round(tax_conf, 3),
        "total": round(tot_conf, 3),
        "currency": round(cur_conf, 3),
        "line_items": round(items_conf, 3),
    }

    payload = {
        "invoice_number": inv_num,
        "invoice_date": inv_date,
        "supplier_name": supplier,
        "customer_name": customer,
        "subtotal": subtotal,
        "tax": tax,
        "total": total,
        "currency": currency,
        "line_items": [
            {
                "line_index": li.line_index,
                "description": li.description,
                "quantity": li.quantity,
                "unit_price": li.unit_price,
                "line_total": li.line_total,
            }
            for li in line_items
        ],
        "confidence_scores": conf_map,
    }

    return ExtractedInvoiceData(
        record_index=record_index,
        source_page_start=page_start,
        source_page_end=page_end,
        invoice_number=inv_num,
        invoice_date=inv_date,
        supplier_name=supplier,
        customer_name=customer,
        subtotal=round(subtotal, 2) if subtotal is not None else None,
        tax=round(tax, 2) if tax is not None else None,
        total=round(total, 2) if total is not None else None,
        currency=currency,
        extraction_source="hybrid_local",
        confidence_json=conf_map,
        raw_ai_json=payload,
        line_items=line_items,
    )


def _call_llm_extraction(
    pages: List[ProcessedPage],
    filename: str,
    record_index: int,
) -> Optional[ExtractedInvoiceData]:
    """Call OpenAI or Gemini API when explicitly configured; returns None on fallback."""
    provider = (settings.llm_provider or "hybrid_local").lower()
    if provider == "hybrid_local":
        return None

    text = "\n\n".join(f"[Page {p.page_number}]\n{p.raw_text}" for p in pages)
    if len(text) > 30_000:
        text = text[:15_000] + "\n...[TRUNCATED]...\n" + text[-15_000:]

    user_prompt = EXTRACTION_USER_PROMPT_TEMPLATE.format(
        filename=filename,
        page_start=pages[0].page_number,
        page_end=pages[-1].page_number,
        method=pages[0].extraction_method,
        text=text,
    )

    try:
        raw_json_str: Optional[str] = None
        if provider == "openai" and settings.openai_api_key:
            resp = httpx.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {settings.openai_api_key}"},
                json={
                    "model": settings.openai_model,
                    "temperature": 0.0,
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {"role": "system", "content": EXTRACTION_SYSTEM_PROMPT},
                        {"role": "user", "content": user_prompt},
                    ],
                },
                timeout=45.0,
            )
            resp.raise_for_status()
            raw_json_str = resp.json()["choices"][0]["message"]["content"]

        elif provider == "gemini" and settings.gemini_api_key:
            url = (
                f"https://generativelanguage.googleapis.com/v1beta/models/"
                f"{settings.gemini_model}:generateContent?key={settings.gemini_api_key}"
            )
            resp = httpx.post(
                url,
                json={
                    "systemInstruction": {"parts": [{"text": EXTRACTION_SYSTEM_PROMPT}]},
                    "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                    "generationConfig": {"temperature": 0.0, "responseMimeType": "application/json"},
                },
                timeout=45.0,
            )
            resp.raise_for_status()
            raw_json_str = resp.json()["candidates"][0]["content"]["parts"][0]["text"]

        if not raw_json_str:
            return None

        parsed = json.loads(raw_json_str)
        line_items = []
        for idx, item in enumerate(parsed.get("line_items") or []):
            line_items.append(
                ExtractedLineItemData(
                    line_index=idx,
                    description=item.get("description"),
                    quantity=parse_amount(item.get("quantity")),
                    unit_price=parse_amount(item.get("unit_price")),
                    line_total=parse_amount(item.get("line_total")),
                )
            )
        return ExtractedInvoiceData(
            record_index=record_index,
            source_page_start=pages[0].page_number,
            source_page_end=pages[-1].page_number,
            invoice_number=parsed.get("invoice_number"),
            invoice_date=parse_date_iso(parsed.get("invoice_date")),
            supplier_name=parsed.get("supplier_name"),
            customer_name=parsed.get("customer_name"),
            subtotal=parse_amount(parsed.get("subtotal")),
            tax=parse_amount(parsed.get("tax")),
            total=parse_amount(parsed.get("total")),
            currency=parsed.get("currency"),
            extraction_source=provider,
            confidence_json=parsed.get("confidence_scores") or {},
            raw_ai_json=parsed,
            line_items=line_items,
        )
    except Exception as exc:
        logger.warning("LLM extraction failed (%s), falling back to hybrid_local: %s", provider, exc)
        return None


def _normalize_col(col_name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", col_name.strip().lower()).strip("_")


def _find_col(col_map: Dict[str, str], aliases: Tuple[str, ...]) -> Optional[str]:
    for alias in aliases:
        if alias in col_map:
            return col_map[alias]
    for norm, orig in col_map.items():
        for alias in aliases:
            if alias in norm:
                return orig
    return None


def _extract_from_spreadsheet(pages: List[ProcessedPage]) -> List[ExtractedInvoiceData]:
    results: List[ExtractedInvoiceData] = []

    for page in pages:
        rows = page.structured_rows
        if not rows:
            continue
        col_map = {_normalize_col(k): k for k in rows[0].keys()}

        c_inv = _find_col(col_map, ("invoice_number", "invoice_no", "inv_no", "inv_number", "invoice_id", "invoice", "doc_no"))
        c_date = _find_col(col_map, ("invoice_date", "inv_date", "issue_date", "date"))
        c_sup = _find_col(col_map, ("supplier_name", "supplier", "vendor_name", "vendor", "seller", "merchant"))
        c_cust = _find_col(col_map, ("customer_name", "customer", "client_name", "client", "buyer", "bill_to"))
        c_sub = _find_col(col_map, ("subtotal", "sub_total", "net_amount", "net"))
        c_tax = _find_col(col_map, ("tax", "vat", "gst", "tax_amount"))
        c_tot = _find_col(col_map, ("total", "grand_total", "total_amount", "amount_due"))
        c_cur = _find_col(col_map, ("currency", "curr", "ccy"))
        c_desc = _find_col(col_map, ("description", "item_description", "item", "product", "service"))
        c_qty = _find_col(col_map, ("quantity", "qty", "units"))
        c_unit = _find_col(col_map, ("unit_price", "price", "rate"))
        c_ltot = _find_col(col_map, ("line_total", "item_total", "line_amount", "extended_amount"))

        # Check if this sheet is a tabular invoice/ledger sheet (has invoice_number or total column)
        if not (c_inv or c_tot or c_sup):
            # Fallback to key-value / text extraction for non-tabular sheets,
            # but skip auxiliary metadata/notes sheets that contain no invoice fields.
            fallback_inv = _extract_with_hybrid_local([page], record_index=len(results))
            if (
                fallback_inv.invoice_number is not None
                or fallback_inv.total is not None
                or fallback_inv.subtotal is not None
            ):
                results.append(fallback_inv)
            continue

        # Group rows by invoice_number when available; otherwise treat each row as its own record
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        order_keys: List[str] = []
        for idx, row in enumerate(rows):
            inv_val = str(row.get(c_inv) or "").strip() if c_inv else ""
            key = inv_val if inv_val else f"__row_{page.page_number}_{idx}"
            if key not in grouped:
                grouped[key] = []
                order_keys.append(key)
            grouped[key].append(row)

        for key in order_keys:
            grp_rows = grouped[key]
            first = grp_rows[0]
            inv_num = str(first.get(c_inv)).strip() if c_inv and first.get(c_inv) is not None else None
            if inv_num == "":
                inv_num = None
            inv_date = parse_date_iso(first.get(c_date)) if c_date else None
            supplier = str(first.get(c_sup)).strip() if c_sup and first.get(c_sup) is not None else None
            if supplier == "":
                supplier = None
            customer = str(first.get(c_cust)).strip() if c_cust and first.get(c_cust) is not None else None
            if customer == "":
                customer = None

            cur_raw = str(first.get(c_cur)).strip().upper() if c_cur and first.get(c_cur) is not None else None
            currency = CURRENCY_SYMBOL_MAP.get(cur_raw, cur_raw) if cur_raw else None
            if currency == "":
                currency = None

            subtotal = parse_amount(first.get(c_sub)) if c_sub else None
            tax = parse_amount(first.get(c_tax)) if c_tax else None
            total = parse_amount(first.get(c_tot)) if c_tot else None

            line_items: List[ExtractedLineItemData] = []
            if c_desc or c_ltot or (c_qty and c_unit):
                for l_idx, r in enumerate(grp_rows):
                    desc = str(r.get(c_desc)).strip() if c_desc and r.get(c_desc) is not None else None
                    qty = parse_amount(r.get(c_qty)) if c_qty else None
                    unit = parse_amount(r.get(c_unit)) if c_unit else None
                    ltot = parse_amount(r.get(c_ltot)) if c_ltot else None
                    if desc or qty is not None or unit is not None or ltot is not None:
                        line_items.append(
                            ExtractedLineItemData(
                                line_index=l_idx,
                                description=desc,
                                quantity=qty,
                                unit_price=unit,
                                line_total=round(ltot, 2) if ltot is not None else None,
                            )
                        )

            conf = {
                "invoice_number": 0.98 if inv_num else 0.0,
                "invoice_date": 0.96 if inv_date else 0.0,
                "supplier_name": 0.98 if supplier else 0.0,
                "customer_name": 0.96 if customer else 0.0,
                "subtotal": 0.98 if subtotal is not None else 0.0,
                "tax": 0.98 if tax is not None else 0.0,
                "total": 0.98 if total is not None else 0.0,
                "currency": 0.98 if currency else 0.0,
                "line_items": 0.95 if line_items else 0.0,
            }

            results.append(
                ExtractedInvoiceData(
                    record_index=len(results),
                    source_page_start=page.page_number,
                    source_page_end=page.page_number,
                    invoice_number=inv_num,
                    invoice_date=inv_date,
                    supplier_name=supplier,
                    customer_name=customer,
                    subtotal=round(subtotal, 2) if subtotal is not None else None,
                    tax=round(tax, 2) if tax is not None else None,
                    total=round(total, 2) if total is not None else None,
                    currency=currency,
                    extraction_source="spreadsheet_structured",
                    confidence_json=conf,
                    raw_ai_json={"sheet": page.sheet_name, "row_count": len(grp_rows)},
                    line_items=line_items,
                )
            )

    return results


def extract_invoices_from_document(
    processed: ProcessedDocument,
    filename: str,
) -> List[ExtractedInvoiceData]:
    """Extract one or more structured invoices from a processed PDF, image, or spreadsheet."""
    if not processed.pages:
        return []

    if all(p.extraction_method == "spreadsheet" for p in processed.pages):
        return _extract_from_spreadsheet(processed.pages)

    segments = segment_pages_into_invoices(processed.pages)
    extracted: List[ExtractedInvoiceData] = []
    for idx, seg_pages in enumerate(segments):
        llm_res = _call_llm_extraction(seg_pages, filename=filename, record_index=idx)
        if llm_res is not None:
            extracted.append(llm_res)
        else:
            extracted.append(_extract_with_hybrid_local(seg_pages, record_index=idx))
    return extracted

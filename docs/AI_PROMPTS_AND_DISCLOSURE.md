# AI Prompts & Disclosure of AI-Assisted Development

## 1. Production AI Extraction Prompts (Task 2)

The prompt templates below are embedded in [ai_extractor.py](file:///c:/Users/HP%20ZBOOK/Desktop/Docoment%20Analyzer/backend/app/services/ai_extractor.py) and invoked whenever `LLM_PROVIDER` is configured to `openai` or `gemini`:

### System Prompt (`EXTRACTION_SYSTEM_PROMPT`)
```text
You are a precision financial document extraction AI.
Extract structured invoice/receipt information from the provided document text.
CRITICAL RULES:
1. Return ONLY valid JSON matching the exact schema below.
2. NEVER invent, guess, or extrapolate missing values. If a field is absent or uncertain, return null.
3. Normalize invoice_date to ISO format YYYY-MM-DD when clearly parseable; otherwise return null.
4. Return numeric values (subtotal, tax, total, quantity, unit_price, line_total) as plain numbers (no currency symbols or commas), or null if absent.
5. Normalize currency to a 3-letter ISO 4217 code (e.g., USD, EUR, GBP, CAD, AUD, INR, BDT) when identifiable; otherwise null.
6. Provide per-field confidence scores between 0.0 and 1.0 in confidence_scores.
```

### User Prompt Template (`EXTRACTION_USER_PROMPT_TEMPLATE`)
```text
Document filename: {filename}
Page range: {page_start}-{page_end}
Extraction method: {method}

--- DOCUMENT TEXT ---
{text}
--- END DOCUMENT TEXT ---
```

### Guardrails Against Hallucination
- `temperature=0.0` and strict JSON response format (`response_format={"type": "json_object"}` / `responseMimeType: "application/json"`).
- Post-parse sanitization via `parse_amount()` and `parse_date_iso()` rejects malformed numbers or unparseable dates to `null` rather than coercing guesses.
- Automatic fallback to `hybrid_local` ensures deterministic offline availability when no external LLM API key is configured.

---

## 2. Disclosure of AI-Assisted Development
- An AI coding assistant (Google Antigravity) was used to scaffold the FastAPI backend, React/TypeScript frontend, OpenCV/RapidOCR processing pipeline, validation/cross-verification engine, synthetic benchmark dataset generator, and automated pytest suite.
- All code, tests, and evaluation benchmarks were executed and verified locally on the actual runtime environment; all reported test results and evaluation metrics in `docs/EVALUATION_REPORT.md` come directly from measured local runs rather than estimates.

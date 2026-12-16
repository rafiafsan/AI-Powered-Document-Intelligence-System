export interface LineItem {
  id?: number | null;
  line_index: number;
  description: string | null;
  quantity: number | null;
  unit_price: number | null;
  line_total: number | null;
}

export interface ExtractedInvoice {
  id: string;
  document_id: string;
  record_index: number;
  source_page_start: number | null;
  source_page_end: number | null;
  invoice_number: string | null;
  invoice_date: string | null;
  supplier_name: string | null;
  customer_name: string | null;
  subtotal: number | null;
  tax: number | null;
  total: number | null;
  currency: string | null;
  extraction_source: string;
  confidence_json: Record<string, number>;
  needs_review: boolean;
  verified_by_human: boolean;
  line_items: LineItem[];
  created_at: string;
  updated_at: string;
}

export interface ValidationErrorItem {
  id: number;
  document_id: string;
  invoice_id: string | null;
  rule_code: string;
  severity: "error" | "warning" | "info" | string;
  field_name: string | null;
  message: string;
  expected_value: string | null;
  actual_value: string | null;
  resolved: boolean;
  created_at: string;
}

export interface ProcessingHistoryItem {
  id: number;
  document_id: string;
  event_type: string;
  status: string;
  actor: string;
  message: string;
  details_json: Record<string, unknown>;
  created_at: string;
}

export interface DocumentPageItem {
  id: number;
  page_number: number;
  sheet_name: string | null;
  extraction_method: string;
  raw_text: string;
  ocr_confidence: number | null;
}

export interface CrossVerificationItem {
  id: number;
  source_document_id: string;
  target_document_id: string;
  source_filename: string | null;
  target_filename: string | null;
  source_invoice_id: string | null;
  target_invoice_id: string | null;
  verification_type: "pdf_pdf" | "pdf_excel" | string;
  match_key: string;
  status: "matched" | "mismatch" | "missing_counterpart" | string;
  discrepancies_json: Array<{
    field: string;
    source_value: unknown;
    target_value: unknown;
    difference?: number;
  }>;
  created_at: string;
}

export interface DocumentSummary {
  id: string;
  filename: string;
  file_extension: string;
  mime_type: string;
  file_size_bytes: number;
  file_sha256: string;
  page_count: number;
  status: "queued" | "processing" | "completed" | "needs_review" | "failed" | string;
  progress_pct: number;
  processing_ms: number | null;
  error_message: string | null;
  uploaded_at: string;
  processed_at: string | null;
  invoice_count: number;
  error_count: number;
  primary_invoice_number: string | null;
  primary_supplier: string | null;
  primary_total: number | null;
  primary_currency: string | null;
  needs_review: boolean;
}

export interface DocumentDetail extends DocumentSummary {
  invoices: ExtractedInvoice[];
  validation_errors: ValidationErrorItem[];
  history: ProcessingHistoryItem[];
  cross_verifications: CrossVerificationItem[];
}

export interface SearchResultItem {
  document: DocumentSummary;
  score: number;
  match_reason: string;
  snippet: string;
}

export interface SearchResponse {
  query: string;
  mode: string;
  total: number;
  results: SearchResultItem[];
}

export interface DashboardStats {
  total_documents: number;
  queued: number;
  processing: number;
  completed: number;
  needs_review: number;
  failed: number;
  total_pages_processed: number;
  total_invoices_extracted: number;
  unresolved_validation_errors: number;
  cross_verification_mismatches: number;
  avg_processing_ms: number | null;
}

export interface ManualCorrectionPayload {
  invoice_number: string | null;
  invoice_date: string | null;
  supplier_name: string | null;
  customer_name: string | null;
  subtotal: number | null;
  tax: number | null;
  total: number | null;
  currency: string | null;
  line_items: LineItem[];
  actor: string;
  comment?: string;
}

import type {
  CrossVerificationItem,
  DashboardStats,
  DocumentDetail,
  DocumentPageItem,
  DocumentSummary,
  ExtractedInvoice,
  ManualCorrectionPayload,
  SearchResponse,
} from "./types";

const API_BASE = import.meta.env.VITE_API_BASE || "";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, init);
  if (!res.ok) {
    let msg = `Request failed (${res.status})`;
    try {
      const data = await res.json();
      msg = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail || data);
    } catch {
      msg = await res.text();
    }
    throw new Error(msg);
  }
  if (res.status === 204) {
    return undefined as T;
  }
  return res.json() as Promise<T>;
}

export async function fetchStats(): Promise<DashboardStats> {
  return request<DashboardStats>("/api/stats");
}

export async function fetchDocuments(params?: {
  status?: string;
  file_type?: string;
  needs_review?: boolean;
}): Promise<DocumentSummary[]> {
  const qs = new URLSearchParams();
  if (params?.status) qs.set("status", params.status);
  if (params?.file_type) qs.set("file_type", params.file_type);
  if (params?.needs_review !== undefined) qs.set("needs_review", String(params.needs_review));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request<DocumentSummary[]>(`/api/documents${suffix}`);
}

export async function fetchDocumentDetail(id: string): Promise<DocumentDetail> {
  return request<DocumentDetail>(`/api/documents/${encodeURIComponent(id)}`);
}

export async function fetchDocumentPages(
  id: string,
  pageFrom = 1,
  limit = 10
): Promise<DocumentPageItem[]> {
  return request<DocumentPageItem[]>(
    `/api/documents/${encodeURIComponent(id)}/pages?page_from=${pageFrom}&limit=${limit}`
  );
}

export async function uploadFiles(files: File[]): Promise<{
  uploaded: Array<{ id: string; filename: string; status: string }>;
  rejected: Array<{ filename: string; reason: string }>;
}> {
  const form = new FormData();
  for (const f of files) {
    form.append("files", f);
  }
  return request("/api/documents/upload", {
    method: "POST",
    body: form,
  });
}

export async function saveInvoiceCorrection(
  documentId: string,
  invoiceId: string,
  payload: ManualCorrectionPayload
): Promise<ExtractedInvoice> {
  return request<ExtractedInvoice>(
    `/api/documents/${encodeURIComponent(documentId)}/invoices/${encodeURIComponent(invoiceId)}`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }
  );
}

export async function reprocessDocument(documentId: string): Promise<void> {
  await request(`/api/documents/${encodeURIComponent(documentId)}/reprocess`, {
    method: "POST",
  });
}

export async function reprocessFailedDocuments(): Promise<Array<{ id: string; filename: string }>> {
  return request(`/api/documents/reprocess-failed`, { method: "POST" });
}

export async function deleteDocument(documentId: string): Promise<void> {
  await request(`/api/documents/${encodeURIComponent(documentId)}`, {
    method: "DELETE",
  });
}

export async function searchDocuments(params: {
  q: string;
  mode: "keyword" | "semantic" | "hybrid";
  status?: string;
  file_type?: string;
  supplier?: string;
  needs_review?: string;
  date_from?: string;
  date_to?: string;
}): Promise<SearchResponse> {
  const qs = new URLSearchParams();
  qs.set("q", params.q);
  qs.set("mode", params.mode);
  if (params.status) qs.set("status", params.status);
  if (params.file_type) qs.set("file_type", params.file_type);
  if (params.supplier) qs.set("supplier", params.supplier);
  if (params.needs_review === "true" || params.needs_review === "false") {
    qs.set("needs_review", params.needs_review);
  }
  if (params.date_from) qs.set("date_from", params.date_from);
  if (params.date_to) qs.set("date_to", params.date_to);
  return request<SearchResponse>(`/api/search?${qs.toString()}`);
}

export async function runCrossVerification(): Promise<CrossVerificationItem[]> {
  return request<CrossVerificationItem[]>("/api/cross-verify/run", { method: "POST" });
}

export async function fetchCrossVerifications(params?: {
  verification_type?: string;
  status?: string;
}): Promise<CrossVerificationItem[]> {
  const qs = new URLSearchParams();
  if (params?.verification_type) qs.set("verification_type", params.verification_type);
  if (params?.status) qs.set("status", params.status);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request<CrossVerificationItem[]>(`/api/cross-verify${suffix}`);
}

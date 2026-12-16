import React, { useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  FileText,
  Plus,
  RefreshCw,
  Save,
  Trash2,
  X,
  XCircle,
} from "lucide-react";
import {
  deleteDocument,
  fetchDocumentDetail,
  fetchDocumentPages,
  reprocessDocument,
  saveInvoiceCorrection,
} from "../api";
import type { DocumentDetail, DocumentPageItem, ExtractedInvoice, LineItem } from "../types";

interface Props {
  documentId: string | null;
  onClose: () => void;
  onChanged: () => void;
}

const numOrNull = (val: string): number | null => {
  const trimmed = val.trim();
  if (!trimmed) return null;
  const n = Number(trimmed);
  return Number.isFinite(n) ? n : null;
};

export const DocumentInspector: React.FC<Props> = ({ documentId, onClose, onChanged }) => {
  const [detail, setDetail] = useState<DocumentDetail | null>(null);
  const [loading, setLoading] = useState(false);
  const [activeInvIdx, setActiveInvIdx] = useState(0);
  const [pages, setPages] = useState<DocumentPageItem[]>([]);
  const [pageFrom, setPageFrom] = useState(1);
  const [subTab, setSubTab] = useState<"extract" | "pages" | "history">("extract");

  // Editable invoice form state
  const [form, setForm] = useState({
    invoice_number: "",
    invoice_date: "",
    supplier_name: "",
    customer_name: "",
    subtotal: "",
    tax: "",
    total: "",
    currency: "",
    comment: "",
  });
  const [lineItems, setLineItems] = useState<LineItem[]>([]);
  const [saving, setSaving] = useState(false);
  const [saveMsg, setSaveMsg] = useState<string | null>(null);

  const loadDetail = async (id: string) => {
    setLoading(true);
    try {
      const d = await fetchDocumentDetail(id);
      setDetail(d);
      setActiveInvIdx(0);
      const p = await fetchDocumentPages(id, 1, 10);
      setPages(p);
      setPageFrom(1);
    } catch (e) {
      console.error(e);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (documentId) {
      setSaveMsg(null);
      void loadDetail(documentId);
    } else {
      setDetail(null);
    }
  }, [documentId]);

  const activeInvoice: ExtractedInvoice | null =
    detail && detail.invoices.length > 0 ? detail.invoices[activeInvIdx] || detail.invoices[0] : null;

  useEffect(() => {
    if (activeInvoice) {
      setForm({
        invoice_number: activeInvoice.invoice_number ?? "",
        invoice_date: activeInvoice.invoice_date ?? "",
        supplier_name: activeInvoice.supplier_name ?? "",
        customer_name: activeInvoice.customer_name ?? "",
        subtotal: activeInvoice.subtotal !== null ? String(activeInvoice.subtotal) : "",
        tax: activeInvoice.tax !== null ? String(activeInvoice.tax) : "",
        total: activeInvoice.total !== null ? String(activeInvoice.total) : "",
        currency: activeInvoice.currency ?? "",
        comment: "",
      });
      setLineItems(activeInvoice.line_items.map((li) => ({ ...li })));
    }
  }, [activeInvoice]);

  if (!documentId) return null;

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!detail || !activeInvoice) return;
    setSaving(true);
    setSaveMsg(null);
    try {
      await saveInvoiceCorrection(detail.id, activeInvoice.id, {
        invoice_number: form.invoice_number.trim() || null,
        invoice_date: form.invoice_date.trim() || null,
        supplier_name: form.supplier_name.trim() || null,
        customer_name: form.customer_name.trim() || null,
        subtotal: numOrNull(form.subtotal),
        tax: numOrNull(form.tax),
        total: numOrNull(form.total),
        currency: form.currency.trim().toUpperCase() || null,
        line_items: lineItems,
        actor: "reviewer",
        comment: form.comment.trim() || undefined,
      });
      setSaveMsg("Saved correction and re-validated invoice.");
      await loadDetail(detail.id);
      onChanged();
    } catch (err) {
      setSaveMsg(err instanceof Error ? err.message : "Failed to save correction");
    } finally {
      setSaving(false);
    }
  };

  const handleReprocess = async () => {
    if (!detail) return;
    await reprocessDocument(detail.id);
    onChanged();
    setTimeout(() => void loadDetail(detail.id), 600);
  };

  const handleDelete = async () => {
    if (!detail) return;
    await deleteDocument(detail.id);
    onChanged();
    onClose();
  };

  const loadPagesRange = async (startPage: number) => {
    if (!detail) return;
    const clamped = Math.max(1, startPage);
    setPageFrom(clamped);
    const p = await fetchDocumentPages(detail.id, clamped, 10);
    setPages(p);
  };

  const confBadge = (field: string) => {
    const val = activeInvoice?.confidence_json?.[field];
    if (val === undefined) return null;
    const pct = Math.round(val * 100);
    const cls =
      pct >= 80
        ? "bg-emerald-100 text-emerald-700"
        : pct >= 60
        ? "bg-amber-100 text-amber-700"
        : "bg-rose-100 text-rose-700";
    return <span className={`rounded px-1.5 py-0.5 text-[10px] font-medium ${cls}`}>{pct}%</span>;
  };

  return (
    <div className="fixed inset-y-0 right-0 z-40 flex w-full max-w-3xl flex-col border-l border-slate-200 bg-white shadow-2xl">
      {/* Header */}
      <div className="flex items-center justify-between border-b border-slate-200 px-5 py-4">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <FileText className="h-5 w-5 shrink-0 text-indigo-600" />
            <h2 className="truncate text-base font-semibold text-slate-900">
              {detail?.filename || "Loading document..."}
            </h2>
          </div>
          {detail && (
            <p className="mt-0.5 text-xs text-slate-500">
              {detail.file_extension.toUpperCase()} · {detail.page_count} page(s) ·{" "}
              {detail.processing_ms ? `${detail.processing_ms} ms` : "pending"} · SHA256{" "}
              <code className="text-[11px]">{detail.file_sha256.slice(0, 12)}</code>
            </p>
          )}
        </div>
        <div className="flex items-center gap-2">
          {detail && (
            <>
              <button
                onClick={() => void handleReprocess()}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                title="Reprocess document"
              >
                <RefreshCw className="h-3.5 w-3.5" /> Reprocess
              </button>
              <button
                onClick={() => void handleDelete()}
                className="inline-flex items-center gap-1 rounded-lg border border-rose-200 px-2.5 py-1.5 text-xs font-medium text-rose-700 hover:bg-rose-50"
                title="Delete document"
              >
                <Trash2 className="h-3.5 w-3.5" />
              </button>
            </>
          )}
          <button
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
          >
            <X className="h-5 w-5" />
          </button>
        </div>
      </div>

      {/* Sub-navigation */}
      <div className="flex border-b border-slate-200 bg-slate-50 px-5 text-xs font-medium">
        {(
          [
            ["extract", `Extracted Data (${detail?.invoices.length ?? 0})`],
            ["pages", `Raw Text / OCR (${detail?.page_count ?? 0})`],
            ["history", `Audit History (${detail?.history.length ?? 0})`],
          ] as const
        ).map(([key, label]) => (
          <button
            key={key}
            onClick={() => setSubTab(key)}
            className={`border-b-2 px-4 py-2.5 transition ${
              subTab === key
                ? "border-indigo-600 text-indigo-600"
                : "border-transparent text-slate-600 hover:text-slate-900"
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {/* Body */}
      <div className="flex-1 overflow-y-auto p-5">
        {loading && <p className="text-sm text-slate-500">Loading document details...</p>}

        {detail?.error_message && (
          <div className="mb-4 flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-800">
            <XCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <div>
              <p className="font-semibold">Processing Error</p>
              <p>{detail.error_message}</p>
            </div>
          </div>
        )}

        {detail && subTab === "extract" && (
          <div className="space-y-5">
            {/* Validation Errors */}
            {detail.validation_errors.length > 0 ? (
              <div className="rounded-lg border border-amber-200 bg-amber-50/70 p-3.5">
                <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-amber-900">
                  <AlertTriangle className="h-4 w-4 text-amber-600" />
                  Validation Findings ({detail.validation_errors.length})
                </div>
                <ul className="space-y-1.5">
                  {detail.validation_errors.map((err) => (
                    <li
                      key={err.id}
                      className="flex items-start justify-between gap-3 rounded bg-white/80 px-2.5 py-1.5 text-xs border border-amber-100"
                    >
                      <div>
                        <span
                          className={`mr-1.5 inline-block rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase ${
                            err.severity === "error"
                              ? "bg-rose-100 text-rose-700"
                              : "bg-amber-100 text-amber-800"
                          }`}
                        >
                          {err.rule_code}
                        </span>
                        <span className="text-slate-800">{err.message}</span>
                      </div>
                      {(err.expected_value || err.actual_value) && (
                        <span className="shrink-0 text-[11px] text-slate-500">
                          exp: <b>{err.expected_value}</b> / got: <b>{err.actual_value}</b>
                        </span>
                      )}
                    </li>
                  ))}
                </ul>
              </div>
            ) : (
              detail.status === "completed" && (
                <div className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-xs text-emerald-800">
                  <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                  All financial consistency, required field, and duplicate checks passed.
                </div>
              )
            )}

            {/* Multi-invoice selector if >1 */}
            {detail.invoices.length > 1 && (
              <div className="flex flex-wrap gap-1.5">
                {detail.invoices.map((inv, idx) => (
                  <button
                    key={inv.id}
                    onClick={() => setActiveInvIdx(idx)}
                    className={`rounded-lg px-2.5 py-1 text-xs font-medium border ${
                      idx === activeInvIdx
                        ? "border-indigo-600 bg-indigo-50 text-indigo-700"
                        : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
                    }`}
                  >
                    #{idx + 1}: {inv.invoice_number || "Unnamed"}
                  </button>
                ))}
              </div>
            )}

            {/* Editable Invoice Form */}
            {activeInvoice ? (
              <form onSubmit={(e) => void handleSave(e)} className="space-y-4">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                    Structured Fields ({activeInvoice.extraction_source})
                  </span>
                  {activeInvoice.verified_by_human && (
                    <span className="rounded-full bg-indigo-100 px-2.5 py-0.5 text-[11px] font-medium text-indigo-700">
                      Human Verified
                    </span>
                  )}
                </div>

                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="mb-1 flex items-center justify-between text-xs font-medium text-slate-700">
                      <span>Invoice Number</span>
                      {confBadge("invoice_number")}
                    </label>
                    <input
                      value={form.invoice_number}
                      onChange={(e) => setForm({ ...form, invoice_number: e.target.value })}
                      placeholder="null"
                      className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-sm focus:border-indigo-500 focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="mb-1 flex items-center justify-between text-xs font-medium text-slate-700">
                      <span>Invoice Date (YYYY-MM-DD)</span>
                      {confBadge("invoice_date")}
                    </label>
                    <input
                      value={form.invoice_date}
                      onChange={(e) => setForm({ ...form, invoice_date: e.target.value })}
                      placeholder="YYYY-MM-DD"
                      className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-sm focus:border-indigo-500 focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="mb-1 flex items-center justify-between text-xs font-medium text-slate-700">
                      <span>Supplier Name</span>
                      {confBadge("supplier_name")}
                    </label>
                    <input
                      value={form.supplier_name}
                      onChange={(e) => setForm({ ...form, supplier_name: e.target.value })}
                      placeholder="null"
                      className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-sm focus:border-indigo-500 focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="mb-1 flex items-center justify-between text-xs font-medium text-slate-700">
                      <span>Customer Name</span>
                      {confBadge("customer_name")}
                    </label>
                    <input
                      value={form.customer_name}
                      onChange={(e) => setForm({ ...form, customer_name: e.target.value })}
                      placeholder="null"
                      className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-sm focus:border-indigo-500 focus:outline-none"
                    />
                  </div>
                </div>

                <div className="grid grid-cols-4 gap-3">
                  <div>
                    <label className="mb-1 flex items-center justify-between text-xs font-medium text-slate-700">
                      <span>Subtotal</span>
                      {confBadge("subtotal")}
                    </label>
                    <input
                      type="number"
                      step="0.01"
                      value={form.subtotal}
                      onChange={(e) => setForm({ ...form, subtotal: e.target.value })}
                      className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-sm focus:border-indigo-500 focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="mb-1 flex items-center justify-between text-xs font-medium text-slate-700">
                      <span>Tax</span>
                      {confBadge("tax")}
                    </label>
                    <input
                      type="number"
                      step="0.01"
                      value={form.tax}
                      onChange={(e) => setForm({ ...form, tax: e.target.value })}
                      className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-sm focus:border-indigo-500 focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="mb-1 flex items-center justify-between text-xs font-medium text-slate-700">
                      <span>Total</span>
                      {confBadge("total")}
                    </label>
                    <input
                      type="number"
                      step="0.01"
                      value={form.total}
                      onChange={(e) => setForm({ ...form, total: e.target.value })}
                      className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-sm font-semibold focus:border-indigo-500 focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="mb-1 flex items-center justify-between text-xs font-medium text-slate-700">
                      <span>Currency</span>
                      {confBadge("currency")}
                    </label>
                    <input
                      value={form.currency}
                      onChange={(e) => setForm({ ...form, currency: e.target.value })}
                      placeholder="USD"
                      className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-sm uppercase focus:border-indigo-500 focus:outline-none"
                    />
                  </div>
                </div>

                {/* Line Items */}
                <div>
                  <div className="mb-2 flex items-center justify-between">
                    <span className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                      Line Items ({lineItems.length})
                    </span>
                    <button
                      type="button"
                      onClick={() =>
                        setLineItems([
                          ...lineItems,
                          {
                            line_index: lineItems.length,
                            description: "",
                            quantity: 1,
                            unit_price: 0,
                            line_total: 0,
                          },
                        ])
                      }
                      className="inline-flex items-center gap-1 rounded border border-slate-200 px-2 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
                    >
                      <Plus className="h-3 w-3" /> Add Item
                    </button>
                  </div>

                  <div className="overflow-x-auto rounded-lg border border-slate-200">
                    <table className="w-full text-left text-xs">
                      <thead className="bg-slate-50 text-slate-600">
                        <tr>
                          <th className="px-2.5 py-2">Description</th>
                          <th className="w-20 px-2 py-2">Qty</th>
                          <th className="w-24 px-2 py-2">Unit Price</th>
                          <th className="w-24 px-2 py-2">Line Total</th>
                          <th className="w-8 px-1 py-2"></th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {lineItems.length === 0 ? (
                          <tr>
                            <td colSpan={5} className="px-3 py-4 text-center text-slate-400">
                              No line items extracted
                            </td>
                          </tr>
                        ) : (
                          lineItems.map((li, idx) => (
                            <tr key={idx}>
                              <td className="px-2 py-1.5">
                                <input
                                  value={li.description ?? ""}
                                  onChange={(e) => {
                                    const next = [...lineItems];
                                    next[idx] = { ...li, description: e.target.value };
                                    setLineItems(next);
                                  }}
                                  className="w-full rounded border border-slate-200 px-2 py-1 text-xs"
                                />
                              </td>
                              <td className="px-2 py-1.5">
                                <input
                                  type="number"
                                  step="0.01"
                                  value={li.quantity ?? ""}
                                  onChange={(e) => {
                                    const next = [...lineItems];
                                    next[idx] = { ...li, quantity: numOrNull(e.target.value) };
                                    setLineItems(next);
                                  }}
                                  className="w-full rounded border border-slate-200 px-2 py-1 text-xs"
                                />
                              </td>
                              <td className="px-2 py-1.5">
                                <input
                                  type="number"
                                  step="0.01"
                                  value={li.unit_price ?? ""}
                                  onChange={(e) => {
                                    const next = [...lineItems];
                                    next[idx] = { ...li, unit_price: numOrNull(e.target.value) };
                                    setLineItems(next);
                                  }}
                                  className="w-full rounded border border-slate-200 px-2 py-1 text-xs"
                                />
                              </td>
                              <td className="px-2 py-1.5">
                                <input
                                  type="number"
                                  step="0.01"
                                  value={li.line_total ?? ""}
                                  onChange={(e) => {
                                    const next = [...lineItems];
                                    next[idx] = { ...li, line_total: numOrNull(e.target.value) };
                                    setLineItems(next);
                                  }}
                                  className="w-full rounded border border-slate-200 px-2 py-1 text-xs"
                                />
                              </td>
                              <td className="px-1 py-1.5 text-center">
                                <button
                                  type="button"
                                  onClick={() => setLineItems(lineItems.filter((_, i) => i !== idx))}
                                  className="text-slate-400 hover:text-rose-600"
                                >
                                  <X className="h-3.5 w-3.5" />
                                </button>
                              </td>
                            </tr>
                          ))
                        )}
                      </tbody>
                    </table>
                  </div>
                </div>

                <div className="flex items-center justify-between gap-3 pt-2">
                  <input
                    value={form.comment}
                    onChange={(e) => setForm({ ...form, comment: e.target.value })}
                    placeholder="Optional correction note for audit trail..."
                    className="flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
                  />
                  <button
                    type="submit"
                    disabled={saving}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
                  >
                    <Save className="h-3.5 w-3.5" />
                    {saving ? "Saving..." : "Save & Re-Validate"}
                  </button>
                </div>

                {saveMsg && (
                  <p className="text-xs font-medium text-indigo-700">{saveMsg}</p>
                )}
              </form>
            ) : (
              <p className="text-sm text-slate-500">No structured invoices extracted for this document.</p>
            )}
          </div>
        )}

        {detail && subTab === "pages" && (
          <div className="space-y-3">
            <div className="flex items-center justify-between text-xs text-slate-600">
              <span>
                Showing pages {pageFrom}–{Math.min(pageFrom + pages.length - 1, detail.page_count)} of{" "}
                {detail.page_count}
              </span>
              <div className="flex items-center gap-2">
                <button
                  disabled={pageFrom <= 1}
                  onClick={() => void loadPagesRange(pageFrom - 10)}
                  className="rounded border border-slate-200 px-2.5 py-1 hover:bg-slate-50 disabled:opacity-40"
                >
                  Prev 10
                </button>
                <button
                  disabled={pageFrom + 10 > detail.page_count}
                  onClick={() => void loadPagesRange(pageFrom + 10)}
                  className="rounded border border-slate-200 px-2.5 py-1 hover:bg-slate-50 disabled:opacity-40"
                >
                  Next 10
                </button>
              </div>
            </div>

            {pages.map((p) => (
              <div key={p.id} className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                <div className="mb-1.5 flex items-center justify-between text-[11px] font-medium text-slate-500">
                  <span>
                    Page {p.page_number}
                    {p.sheet_name ? ` · Sheet: ${p.sheet_name}` : ""}
                  </span>
                  <span>
                    Method: {p.extraction_method}
                    {p.ocr_confidence !== null ? ` · OCR conf ${(p.ocr_confidence * 100).toFixed(1)}%` : ""}
                  </span>
                </div>
                <pre className="max-h-64 overflow-auto whitespace-pre-wrap rounded bg-white p-2.5 font-mono text-[11px] text-slate-800 border border-slate-100">
                  {p.raw_text || "(empty page)"}
                </pre>
              </div>
            ))}
          </div>
        )}

        {detail && subTab === "history" && (
          <div className="space-y-2.5">
            {detail.history.map((h) => (
              <div key={h.id} className="flex items-start gap-2.5 rounded-lg border border-slate-200 p-3 text-xs">
                <Clock className="mt-0.5 h-4 w-4 shrink-0 text-slate-400" />
                <div className="flex-1">
                  <div className="flex items-center justify-between">
                    <span className="font-semibold text-slate-800">
                      {h.event_type.toUpperCase()} ({h.status})
                    </span>
                    <span className="text-[11px] text-slate-400">
                      {new Date(h.created_at).toLocaleString()} · {h.actor}
                    </span>
                  </div>
                  <p className="mt-0.5 text-slate-600">{h.message}</p>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
};

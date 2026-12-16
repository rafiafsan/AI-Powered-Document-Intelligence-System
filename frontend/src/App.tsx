import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  FileSpreadsheet,
  FileText,
  GitCompare,
  Layers,
  RefreshCw,
  RotateCcw,
  Search,
  ShieldCheck,
  XCircle,
} from "lucide-react";
import { fetchDocuments, fetchStats, reprocessFailedDocuments } from "./api";
import { CrossVerifyPanel } from "./components/CrossVerifyPanel";
import { DocumentInspector } from "./components/DocumentInspector";
import { SearchPanel } from "./components/SearchPanel";
import { UploadZone } from "./components/UploadZone";
import type { DashboardStats, DocumentSummary } from "./types";

export function App() {
  const [tab, setTab] = useState<"queue" | "search" | "cross">("queue");
  const [docs, setDocs] = useState<DocumentSummary[]>([]);
  const [stats, setStats] = useState<DashboardStats | null>(null);
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [selectedDocId, setSelectedDocId] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const [d, s] = await Promise.all([
        fetchDocuments({ status: statusFilter || undefined }),
        fetchStats(),
      ]);
      setDocs(d);
      setStats(s);
    } catch (e) {
      console.error("Failed to fetch workspace data:", e);
    }
  }, [statusFilter]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  // Poll automatically while any document is queued or processing
  useEffect(() => {
    const active = docs.some((d) => d.status === "queued" || d.status === "processing");
    if (!active) return;
    const id = setInterval(() => void refresh(), 1200);
    return () => clearInterval(id);
  }, [docs, refresh]);

  const handleRetryFailed = async () => {
    await reprocessFailedDocuments();
    void refresh();
  };

  const statusPill = (doc: DocumentSummary) => {
    switch (doc.status) {
      case "completed":
        return (
          <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2.5 py-0.5 text-xs font-medium text-emerald-700">
            <CheckCircle2 className="h-3.5 w-3.5" /> Completed
          </span>
        );
      case "needs_review":
        return (
          <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2.5 py-0.5 text-xs font-medium text-amber-800">
            <AlertTriangle className="h-3.5 w-3.5" /> Needs Review ({doc.error_count})
          </span>
        );
      case "failed":
        return (
          <span className="inline-flex items-center gap-1 rounded-full bg-rose-100 px-2.5 py-0.5 text-xs font-medium text-rose-700">
            <XCircle className="h-3.5 w-3.5" /> Failed
          </span>
        );
      case "processing":
      case "queued":
        return (
          <span className="inline-flex items-center gap-1 rounded-full bg-indigo-100 px-2.5 py-0.5 text-xs font-medium text-indigo-700">
            <Clock className="h-3.5 w-3.5 animate-spin" /> {doc.status} ({doc.progress_pct}%)
          </span>
        );
      default:
        return <span className="text-xs text-slate-500">{doc.status}</span>;
    }
  };

  return (
    <div className="min-h-screen bg-slate-50">
      {/* Top Navbar */}
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-4 py-3.5 sm:px-6">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-indigo-600 text-white shadow-sm">
              <ShieldCheck className="h-5 w-5" />
            </div>
            <div>
              <h1 className="text-base font-bold text-slate-900">DocuPulse AI</h1>
              <p className="text-xs text-slate-500">
                Financial Document Intelligence · OCR, Validation & Cross-Verification
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            {stats && stats.failed > 0 && (
              <button
                onClick={() => void handleRetryFailed()}
                className="inline-flex items-center gap-1.5 rounded-lg border border-rose-200 bg-rose-50 px-3 py-1.5 text-xs font-semibold text-rose-700 hover:bg-rose-100"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                Retry Failed ({stats.failed})
              </button>
            )}
            <button
              onClick={() => void refresh()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Refresh
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl space-y-5 px-4 py-6 sm:px-6">
        {/* KPI Strip */}
        {stats && (
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
            <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-sm">
              <p className="text-xs text-slate-500">Total Documents</p>
              <p className="mt-1 text-xl font-bold text-slate-900">{stats.total_documents}</p>
              <p className="text-[11px] text-slate-400">{stats.total_pages_processed} pages/sheets</p>
            </div>
            <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-sm">
              <p className="text-xs text-slate-500">Completed Clean</p>
              <p className="mt-1 text-xl font-bold text-emerald-600">{stats.completed}</p>
              <p className="text-[11px] text-slate-400">{stats.total_invoices_extracted} invoices extracted</p>
            </div>
            <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-sm">
              <p className="text-xs text-slate-500">Needs Review</p>
              <p className="mt-1 text-xl font-bold text-amber-600">{stats.needs_review}</p>
              <p className="text-[11px] text-slate-400">{stats.unresolved_validation_errors} validation issue(s)</p>
            </div>
            <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-sm">
              <p className="text-xs text-slate-500">Cross-Verify Alerts</p>
              <p className="mt-1 text-xl font-bold text-indigo-600">{stats.cross_verification_mismatches}</p>
              <p className="text-[11px] text-slate-400">PDF-PDF & PDF-Excel</p>
            </div>
            <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-sm">
              <p className="text-xs text-slate-500">Avg Latency</p>
              <p className="mt-1 text-xl font-bold text-slate-900">
                {stats.avg_processing_ms !== null ? `${Math.round(stats.avg_processing_ms)} ms` : "—"}
              </p>
              <p className="text-[11px] text-rose-500">{stats.failed} failed</p>
            </div>
          </div>
        )}

        {/* Tabs */}
        <div className="flex gap-1 border-b border-slate-200">
          <button
            onClick={() => setTab("queue")}
            className={`inline-flex items-center gap-1.5 border-b-2 px-4 py-2.5 text-sm font-medium transition ${
              tab === "queue"
                ? "border-indigo-600 text-indigo-600"
                : "border-transparent text-slate-600 hover:text-slate-900"
            }`}
          >
            <Layers className="h-4 w-4" />
            Upload & Processing Queue
          </button>
          <button
            onClick={() => setTab("search")}
            className={`inline-flex items-center gap-1.5 border-b-2 px-4 py-2.5 text-sm font-medium transition ${
              tab === "search"
                ? "border-indigo-600 text-indigo-600"
                : "border-transparent text-slate-600 hover:text-slate-900"
            }`}
          >
            <Search className="h-4 w-4" />
            Keyword & Semantic Search
          </button>
          <button
            onClick={() => setTab("cross")}
            className={`inline-flex items-center gap-1.5 border-b-2 px-4 py-2.5 text-sm font-medium transition ${
              tab === "cross"
                ? "border-indigo-600 text-indigo-600"
                : "border-transparent text-slate-600 hover:text-slate-900"
            }`}
          >
            <GitCompare className="h-4 w-4" />
            Cross-Verification
          </button>
        </div>

        {tab === "queue" && (
          <div className="space-y-4">
            <UploadZone onUploaded={() => void refresh()} />

            <div className="rounded-xl border border-slate-200 bg-white shadow-sm overflow-hidden">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-50 px-4 py-3">
                <h2 className="text-sm font-semibold text-slate-800">
                  Processed Documents ({docs.length})
                </h2>
                <select
                  value={statusFilter}
                  onChange={(e) => setStatusFilter(e.target.value)}
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium"
                >
                  <option value="">All Statuses</option>
                  <option value="completed">Completed</option>
                  <option value="needs_review">Needs Review</option>
                  <option value="processing">Processing</option>
                  <option value="queued">Queued</option>
                  <option value="failed">Failed</option>
                </select>
              </div>

              {docs.length === 0 ? (
                <p className="p-8 text-center text-sm text-slate-500">
                  No documents uploaded yet. Drag and drop PDFs, scanned images, Excel workbooks, or CSV files above.
                </p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="border-b border-slate-200 bg-slate-50/60 text-slate-500">
                      <tr>
                        <th className="px-4 py-2.5">Document</th>
                        <th className="px-4 py-2.5">Invoice #</th>
                        <th className="px-4 py-2.5">Supplier</th>
                        <th className="px-4 py-2.5">Total</th>
                        <th className="px-4 py-2.5">Pages</th>
                        <th className="px-4 py-2.5">Status</th>
                        <th className="px-4 py-2.5">Latency</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {docs.map((d) => {
                        const isSheet = [".xlsx", ".xls", ".csv"].includes(d.file_extension);
                        return (
                          <tr
                            key={d.id}
                            onClick={() => setSelectedDocId(d.id)}
                            className={`cursor-pointer transition hover:bg-indigo-50/40 ${
                              selectedDocId === d.id ? "bg-indigo-50/70" : ""
                            }`}
                          >
                            <td className="px-4 py-3">
                              <div className="flex items-center gap-2">
                                {isSheet ? (
                                  <FileSpreadsheet className="h-4 w-4 shrink-0 text-emerald-600" />
                                ) : (
                                  <FileText className="h-4 w-4 shrink-0 text-indigo-600" />
                                )}
                                <span className="font-medium text-slate-900">{d.filename}</span>
                              </div>
                            </td>
                            <td className="px-4 py-3 font-mono text-slate-700">
                              {d.primary_invoice_number || "—"}
                              {d.invoice_count > 1 ? ` (+${d.invoice_count - 1})` : ""}
                            </td>
                            <td className="px-4 py-3 text-slate-700">{d.primary_supplier || "—"}</td>
                            <td className="px-4 py-3 font-semibold text-slate-900">
                              {d.primary_total !== null
                                ? `${d.primary_currency || ""} ${d.primary_total.toFixed(2)}`
                                : "—"}
                            </td>
                            <td className="px-4 py-3 text-slate-600">{d.page_count}</td>
                            <td className="px-4 py-3">{statusPill(d)}</td>
                            <td className="px-4 py-3 text-slate-500">
                              {d.processing_ms !== null ? `${d.processing_ms} ms` : "—"}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </div>
        )}

        {tab === "search" && <SearchPanel onSelectDoc={(id) => setSelectedDocId(id)} />}
        {tab === "cross" && <CrossVerifyPanel onSelectDoc={(id) => setSelectedDocId(id)} />}
      </main>

      <DocumentInspector
        documentId={selectedDocId}
        onClose={() => setSelectedDocId(null)}
        onChanged={() => void refresh()}
      />
    </div>
  );
}

export default App;

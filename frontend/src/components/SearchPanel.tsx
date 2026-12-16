import React, { useState } from "react";
import { Search, Sparkles } from "lucide-react";
import { searchDocuments } from "../api";
import type { SearchResultItem } from "../types";

interface Props {
  onSelectDoc: (id: string) => void;
}

export const SearchPanel: React.FC<Props> = ({ onSelectDoc }) => {
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<"hybrid" | "keyword" | "semantic">("hybrid");
  const [status, setStatus] = useState("");
  const [fileType, setFileType] = useState("");
  const [supplier, setSupplier] = useState("");
  const [needsReview, setNeedsReview] = useState("");
  const [results, setResults] = useState<SearchResultItem[]>([]);
  const [searched, setSearched] = useState(false);
  const [loading, setLoading] = useState(false);

  const handleSearch = async (e?: React.FormEvent) => {
    e?.preventDefault();
    setLoading(true);
    try {
      const res = await searchDocuments({
        q: query,
        mode,
        status: status || undefined,
        file_type: fileType || undefined,
        supplier: supplier || undefined,
        needs_review: needsReview || undefined,
      });
      setResults(res.results);
      setSearched(true);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-4">
      <form
        onSubmit={(e) => void handleSearch(e)}
        className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm space-y-3"
      >
        <div className="flex flex-wrap gap-2">
          <div className="relative flex-1 min-w-[240px]">
            <Search className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search invoices, suppliers, line items, or semantic concepts (e.g. 'cloud infrastructure hosting')..."
              className="w-full rounded-lg border border-slate-300 py-2 pl-9 pr-3 text-sm focus:border-indigo-500 focus:outline-none"
            />
          </div>
          <select
            value={mode}
            onChange={(e) => setMode(e.target.value as "hybrid" | "keyword" | "semantic")}
            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-700"
          >
            <option value="hybrid">Hybrid (FTS5 + Vector)</option>
            <option value="keyword">Keyword (FTS5 BM25)</option>
            <option value="semantic">Semantic (Vector Cosine)</option>
          </select>
          <button
            type="submit"
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
          >
            <Sparkles className="h-4 w-4" />
            {loading ? "Searching..." : "Search"}
          </button>
        </div>

        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
          <input
            value={supplier}
            onChange={(e) => setSupplier(e.target.value)}
            placeholder="Filter supplier..."
            className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs"
          />
          <select
            value={status}
            onChange={(e) => setStatus(e.target.value)}
            className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs"
          >
            <option value="">All Statuses</option>
            <option value="completed">Completed</option>
            <option value="needs_review">Needs Review</option>
            <option value="failed">Failed</option>
          </select>
          <select
            value={fileType}
            onChange={(e) => setFileType(e.target.value)}
            className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs"
          >
            <option value="">All File Types</option>
            <option value=".pdf">PDF</option>
            <option value=".png">PNG</option>
            <option value=".jpg">JPG</option>
            <option value=".tiff">TIFF</option>
            <option value=".xlsx">XLSX</option>
            <option value=".xls">XLS</option>
            <option value=".csv">CSV</option>
          </select>
          <select
            value={needsReview}
            onChange={(e) => setNeedsReview(e.target.value)}
            className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs"
          >
            <option value="">Review Flag: Any</option>
            <option value="true">Flagged for Review</option>
            <option value="false">Verified / Clean</option>
          </select>
        </div>
      </form>

      {searched && (
        <div className="rounded-xl border border-slate-200 bg-white shadow-sm overflow-hidden">
          <div className="border-b border-slate-200 bg-slate-50 px-4 py-2.5 text-xs font-medium text-slate-600">
            Found {results.length} matching document(s) via <span className="font-semibold">{mode}</span> search
          </div>
          {results.length === 0 ? (
            <p className="p-6 text-center text-sm text-slate-500">No documents matched your search criteria.</p>
          ) : (
            <ul className="divide-y divide-slate-100">
              {results.map(({ document, score, match_reason, snippet }) => (
                <li
                  key={document.id}
                  onClick={() => onSelectDoc(document.id)}
                  className="cursor-pointer px-4 py-3 hover:bg-slate-50 transition"
                >
                  <div className="flex items-center justify-between gap-3">
                    <div className="flex items-center gap-2 min-w-0">
                      <span className="truncate text-sm font-semibold text-indigo-700">
                        {document.filename}
                      </span>
                      <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium uppercase text-slate-600">
                        {document.file_extension.replace(".", "")}
                      </span>
                    </div>
                    <div className="flex items-center gap-2 shrink-0 text-xs">
                      <span className="rounded-full bg-indigo-50 px-2 py-0.5 font-medium text-indigo-700">
                        Score {(score * 100).toFixed(0)}% · {match_reason}
                      </span>
                    </div>
                  </div>
                  <div className="mt-1 flex flex-wrap gap-3 text-xs text-slate-600">
                    <span>Invoice: <b>{document.primary_invoice_number || "—"}</b></span>
                    <span>Supplier: <b>{document.primary_supplier || "—"}</b></span>
                    <span>
                      Total: <b>{document.primary_total !== null ? `${document.primary_currency || ""} ${document.primary_total.toFixed(2)}` : "—"}</b>
                    </span>
                  </div>
                  {snippet && (
                    <p className="mt-1.5 truncate rounded bg-slate-50 px-2 py-1 font-mono text-[11px] text-slate-500">
                      {snippet}
                    </p>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
};

import React, { useEffect, useState } from "react";
import { GitCompare, Play, CheckCircle2, AlertTriangle, HelpCircle } from "lucide-react";
import { fetchCrossVerifications, runCrossVerification } from "../api";
import type { CrossVerificationItem } from "../types";

interface Props {
  onSelectDoc: (id: string) => void;
}

export const CrossVerifyPanel: React.FC<Props> = ({ onSelectDoc }) => {
  const [items, setItems] = useState<CrossVerificationItem[]>([]);
  const [filterType, setFilterType] = useState<string>("");
  const [loading, setLoading] = useState(false);

  const load = async () => {
    const res = await fetchCrossVerifications({
      verification_type: filterType || undefined,
    });
    setItems(res);
  };

  useEffect(() => {
    void load();
  }, [filterType]);

  const handleRun = async () => {
    setLoading(true);
    try {
      await runCrossVerification();
      await load();
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div className="flex items-center gap-2.5">
          <div className="rounded-lg bg-indigo-50 p-2 text-indigo-600">
            <GitCompare className="h-5 w-5" />
          </div>
          <div>
            <h3 className="text-sm font-semibold text-slate-900">
              PDF–PDF & PDF–Excel/CSV Cross-Verification
            </h3>
            <p className="text-xs text-slate-500">
              Reconciles extracted PDF/image invoices against duplicate PDFs and spreadsheet ledgers.
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <select
            value={filterType}
            onChange={(e) => setFilterType(e.target.value)}
            className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium"
          >
            <option value="">All Verification Types</option>
            <option value="pdf_excel">PDF vs Excel/CSV</option>
            <option value="pdf_pdf">PDF vs PDF</option>
          </select>
          <button
            onClick={() => void handleRun()}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
          >
            <Play className="h-3.5 w-3.5" />
            {loading ? "Verifying..." : "Run Cross-Verification"}
          </button>
        </div>
      </div>

      <div className="rounded-xl border border-slate-200 bg-white shadow-sm overflow-hidden">
        {items.length === 0 ? (
          <p className="p-8 text-center text-sm text-slate-500">
            No cross-verification records yet. Upload PDFs and Excel/CSV spreadsheets, then click{" "}
            <b>Run Cross-Verification</b>.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-200 bg-slate-50 text-slate-600">
                <tr>
                  <th className="px-4 py-2.5">Type</th>
                  <th className="px-4 py-2.5">Match Key</th>
                  <th className="px-4 py-2.5">Source Document</th>
                  <th className="px-4 py-2.5">Counterpart Document</th>
                  <th className="px-4 py-2.5">Status</th>
                  <th className="px-4 py-2.5">Discrepancies</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {items.map((item) => (
                  <tr key={item.id} className="hover:bg-slate-50/70">
                    <td className="px-4 py-3 font-mono uppercase text-[11px] text-slate-600">
                      {item.verification_type.replace("_", " ↔ ")}
                    </td>
                    <td className="px-4 py-3 font-semibold text-slate-800">{item.match_key}</td>
                    <td className="px-4 py-3">
                      <button
                        onClick={() => onSelectDoc(item.source_document_id)}
                        className="text-indigo-600 hover:underline font-medium"
                      >
                        {item.source_filename || item.source_document_id}
                      </button>
                    </td>
                    <td className="px-4 py-3">
                      <button
                        onClick={() => onSelectDoc(item.target_document_id)}
                        className="text-indigo-600 hover:underline font-medium"
                      >
                        {item.target_filename || item.target_document_id}
                      </button>
                    </td>
                    <td className="px-4 py-3">
                      {item.status === "matched" && (
                        <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2 py-0.5 font-medium text-emerald-700">
                          <CheckCircle2 className="h-3 w-3" /> Matched
                        </span>
                      )}
                      {item.status === "mismatch" && (
                        <span className="inline-flex items-center gap-1 rounded-full bg-rose-100 px-2 py-0.5 font-medium text-rose-700">
                          <AlertTriangle className="h-3 w-3" /> Mismatch
                        </span>
                      )}
                      {item.status === "missing_counterpart" && (
                        <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2 py-0.5 font-medium text-amber-800">
                          <HelpCircle className="h-3 w-3" /> Missing Counterpart
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      {item.discrepancies_json.length === 0 ? (
                        <span className="text-slate-400">None</span>
                      ) : (
                        <ul className="space-y-1">
                          {item.discrepancies_json.map((d, i) => (
                            <li key={i} className="text-[11px] text-slate-700">
                              <b>{d.field}:</b>{" "}
                              <span className="text-rose-700">{String(d.source_value)}</span> vs{" "}
                              <span className="text-indigo-700">{String(d.target_value)}</span>
                            </li>
                          ))}
                        </ul>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
};

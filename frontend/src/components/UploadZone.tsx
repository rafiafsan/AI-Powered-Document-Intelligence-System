import React, { useRef, useState } from "react";
import { UploadCloud, FileCheck2, AlertCircle } from "lucide-react";
import { uploadFiles } from "../api";

interface Props {
  onUploaded: () => void;
}

export const UploadZone: React.FC<Props> = ({ onUploaded }) => {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [dragging, setDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [feedback, setFeedback] = useState<{ type: "ok" | "err"; text: string } | null>(null);

  const handleFiles = async (fileList: FileList | null) => {
    if (!fileList || fileList.length === 0) return;
    const files = Array.from(fileList);
    setUploading(true);
    setFeedback(null);
    try {
      const res = await uploadFiles(files);
      const okCount = res.uploaded.length;
      const rejCount = res.rejected.length;
      const msg =
        rejCount > 0
          ? `Queued ${okCount} document(s). Rejected ${rejCount}: ${res.rejected.map((r) => `${r.filename} (${r.reason})`).join(", ")}`
          : `Queued ${okCount} document(s) for background OCR, extraction, and validation.`;
      setFeedback({ type: okCount > 0 ? "ok" : "err", text: msg });
      onUploaded();
    } catch (err) {
      setFeedback({ type: "err", text: err instanceof Error ? err.message : "Upload failed" });
    } finally {
      setUploading(false);
      if (inputRef.current) inputRef.current.value = "";
    }
  };

  return (
    <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          void handleFiles(e.dataTransfer.files);
        }}
        onClick={() => inputRef.current?.click()}
        className={`flex cursor-pointer flex-col items-center justify-center rounded-lg border-2 border-dashed px-6 py-7 text-center transition ${
          dragging
            ? "border-indigo-500 bg-indigo-50/70"
            : "border-slate-300 bg-slate-50/50 hover:border-indigo-400 hover:bg-slate-50"
        }`}
      >
        <input
          ref={inputRef}
          type="file"
          multiple
          accept=".pdf,.jpg,.jpeg,.png,.tif,.tiff,.xlsx,.xls,.csv"
          className="hidden"
          onChange={(e) => void handleFiles(e.target.files)}
        />
        <div className="mb-3 rounded-full bg-indigo-100 p-3 text-indigo-600">
          <UploadCloud className="h-6 w-6" />
        </div>
        <p className="text-sm font-semibold text-slate-800">
          {uploading ? "Uploading documents..." : "Drop financial documents here or click to browse"}
        </p>
        <p className="mt-1 text-xs text-slate-500">
          Supports multi-file upload: PDF (digital & scanned, up to 1000+ pages), JPG, PNG, TIFF, XLSX, XLS, CSV
        </p>
      </div>

      {feedback && (
        <div
          className={`mt-3 flex items-start gap-2 rounded-lg px-3 py-2 text-xs ${
            feedback.type === "ok"
              ? "border border-emerald-200 bg-emerald-50 text-emerald-800"
              : "border border-rose-200 bg-rose-50 text-rose-800"
          }`}
        >
          {feedback.type === "ok" ? (
            <FileCheck2 className="mt-0.5 h-4 w-4 shrink-0" />
          ) : (
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
          )}
          <span>{feedback.text}</span>
        </div>
      )}
    </div>
  );
};

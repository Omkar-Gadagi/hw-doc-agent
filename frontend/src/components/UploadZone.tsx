import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState, type DragEvent } from "react";
import { uploadFiles } from "../lib/api";
import type { UploadResult } from "../lib/types";
import { Button, ErrorText } from "./ui";

const ACCEPT = [
  ".csv,.tsv,.xlsx,.xlsm,.xls",
  ".pdf",
  ".png,.jpg,.jpeg,.webp,.bmp,.tif,.tiff",
  ".json,.yaml,.yml,.toml,.ini,.cfg,.conf,.h,.hpp,.dts",
  ".kicad_sch,.kicad_pcb,.net,.sch",
  ".md,.txt,.docx,.docm,.doc,.html,.htm,.rst",
  ".zip,.gbr,.ger,.gtl,.gbl,.gts,.gbs,.gto,.gbo,.gtp,.gbp,.gko,.gm1,.gml,.pho,.art,.g1,.g2,.g3,.g4,.drl,.xln,.exc,.nc",
].join(",");

export default function UploadZone({ projectId }: { projectId: string }) {
  const inputRef = useRef<HTMLInputElement>(null);
  const queryClient = useQueryClient();
  const [dragging, setDragging] = useState(false);
  const [progress, setProgress] = useState<number | null>(null);
  const [result, setResult] = useState<UploadResult | null>(null);
  const [error, setError] = useState<unknown>(null);

  async function send(files: File[]) {
    if (!files.length) return;
    setError(null);
    setResult(null);
    setProgress(0);
    try {
      const res = await uploadFiles(projectId, files, setProgress);
      setResult(res);
      queryClient.invalidateQueries({ queryKey: ["files", projectId] });
      queryClient.invalidateQueries({ queryKey: ["projects"] });
    } catch (err) {
      setError(err);
    } finally {
      setProgress(null);
      if (inputRef.current) inputRef.current.value = "";
    }
  }

  function onDrop(e: DragEvent) {
    e.preventDefault();
    setDragging(false);
    send(Array.from(e.dataTransfer.files));
  }

  return (
    <div className="space-y-3">
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        className={`flex flex-col items-center justify-center gap-2 rounded-lg border-2 border-dashed px-4 py-8 text-center transition-colors ${
          dragging ? "border-teal-600 bg-teal-50" : "border-slate-300"
        }`}
      >
        <p className="text-sm text-slate-700">Drop BOMs, pin maps, datasheets, firmware configs and board photos here</p>
        <p className="text-xs text-slate-500">or</p>
        <Button variant="secondary" onClick={() => inputRef.current?.click()} disabled={progress !== null}>
          Choose files
        </Button>
        <input
          ref={inputRef}
          type="file"
          multiple
          accept={ACCEPT}
          className="hidden"
          onChange={(e) => send(Array.from(e.target.files ?? []))}
        />
        {progress !== null && (
          <div className="mt-2 w-full max-w-xs">
            <div className="h-1.5 overflow-hidden rounded-full bg-slate-200">
              <div className="h-full bg-teal-600 transition-all" style={{ width: `${Math.round(progress * 100)}%` }} />
            </div>
            <p className="mt-1 text-xs text-slate-500">Uploading… {Math.round(progress * 100)}%</p>
          </div>
        )}
      </div>

      <ErrorText error={error} />
      {result && (result.duplicates.length > 0 || result.rejected.length > 0 || result.uploaded.length > 0) && (
        <ul className="space-y-0.5 text-sm">
          {result.uploaded.length > 0 && (
            <li className="text-emerald-700">
              Added {result.uploaded.length} {result.uploaded.length === 1 ? "file" : "files"}.
            </li>
          )}
          {result.duplicates.map((d) => (
            <li key={`d-${d.filename}`} className="text-amber-700">
              {d.filename}: already in this project (same content), skipped.
            </li>
          ))}
          {result.rejected.map((r) => (
            <li key={`r-${r.filename}`} className="text-red-700">
              {r.filename}: {r.reason}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

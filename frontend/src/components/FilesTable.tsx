import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, downloadFile } from "../lib/api";
import { formatBytes } from "../lib/format";
import { FILE_KIND_LABELS, type FileKind, type ProjectFile } from "../lib/types";
import { Button, ErrorText } from "./ui";

const KINDS = Object.keys(FILE_KIND_LABELS) as FileKind[];

export default function FilesTable({ projectId, files }: { projectId: string; files: ProjectFile[] }) {
  const queryClient = useQueryClient();
  const [error, setError] = useState<unknown>(null);
  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ["files", projectId] });
    queryClient.invalidateQueries({ queryKey: ["projects"] });
  };

  const setKind = useMutation({
    mutationFn: ({ id, kind }: { id: string; kind: FileKind }) => api.setFileKind(id, kind),
    onSuccess: refresh,
    onError: setError,
  });
  const remove = useMutation({
    mutationFn: (id: string) => api.deleteFile(id),
    onSuccess: refresh,
    onError: setError,
  });

  if (files.length === 0) {
    return <p className="text-sm text-slate-500">No files yet.</p>;
  }

  return (
    <div className="space-y-2">
      <ErrorText error={error} />
      <div className="overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead className="text-xs uppercase tracking-wide text-slate-500">
            <tr>
              <th className="w-full py-2 pr-3 font-medium">File</th>
              <th className="py-2 pr-3 font-medium">Type</th>
              <th className="py-2 pr-3 text-right font-medium">Size</th>
              <th className="py-2" />
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {files.map((f) => (
              <tr key={f.id}>
                <td className="max-w-0 py-2 pr-3">
                  <button
                    className="block truncate text-left text-teal-800 hover:underline"
                    title={`${f.original_name}\nsha256 ${f.sha256}`}
                    onClick={() => downloadFile(f).catch(setError)}
                  >
                    {f.original_name}
                  </button>
                </td>
                <td className="py-2 pr-3">
                  <select
                    aria-label={`Type of ${f.original_name}`}
                    className="rounded-md border border-slate-300 bg-white px-2 py-1 text-sm"
                    value={f.kind}
                    onChange={(e) => setKind.mutate({ id: f.id, kind: e.target.value as FileKind })}
                  >
                    {KINDS.map((k) => (
                      <option key={k} value={k}>
                        {FILE_KIND_LABELS[k]}
                      </option>
                    ))}
                  </select>
                </td>
                <td className="whitespace-nowrap py-2 pr-3 text-right font-mono text-xs text-slate-600">
                  {formatBytes(f.size_bytes)}
                </td>
                <td className="py-2 text-right">
                  <Button
                    variant="ghost"
                    className="text-xs"
                    onClick={() => {
                      if (confirm(`Delete ${f.original_name}? This cannot be undone.`)) remove.mutate(f.id);
                    }}
                  >
                    Delete
                  </Button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams } from "react-router";
import DiffView from "../components/DiffView";
import { Button, ErrorText, Spinner } from "../components/ui";
import { api, downloadChangelog } from "../lib/api";

export default function ChangeLogPage() {
  const { projectId = "" } = useParams();
  const [unreleased, setUnreleased] = useState(false);
  const [view, setView] = useState<"entries" | "markdown">("entries");
  const [dlError, setDlError] = useState<unknown>(null);
  const log = useQuery({
    queryKey: ["changelog", projectId, unreleased],
    queryFn: () => api.changelog(projectId, unreleased),
  });

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <Link to={`/projects/${projectId}/profile`} className="text-xs text-slate-500 hover:text-slate-800">
            ← Hardware profile
          </Link>
          <h1 className="text-xl font-semibold">Change Log</h1>
          <p className="max-w-2xl text-sm text-slate-500">
            Built only from approved profile versions: each entry is the diff from the previous approved version.
            Nothing here is written by an AI, so the same versions always give the same document.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <label className="inline-flex items-center gap-1.5 text-sm text-slate-600">
            <input type="checkbox" checked={unreleased} onChange={(e) => setUnreleased(e.target.checked)} />
            Include unreleased draft
          </label>
          <div className="inline-flex rounded-md text-sm ring-1 ring-slate-300">
            {(["entries", "markdown"] as const).map((x) => (
              <button
                key={x}
                onClick={() => setView(x)}
                className={`px-3 py-1 first:rounded-l-md last:rounded-r-md ${view === x ? "bg-slate-800 text-white" : "bg-white"}`}
              >
                {x === "entries" ? "Entries" : "Markdown"}
              </button>
            ))}
          </div>
          <Button variant="secondary" onClick={() => downloadChangelog(projectId, unreleased).catch(setDlError)}>
            Download .md
          </Button>
        </div>
      </div>
      <ErrorText error={log.error ?? dlError} />
      {log.isPending && <Spinner />}
      {log.data && log.data.entries.length === 0 && (
        <p className="text-sm text-slate-600">
          No approved versions yet. Approve a profile at Gate 1 to start the Change Log.
        </p>
      )}
      {log.data && view === "markdown" && (
        <pre className="overflow-auto rounded-lg bg-slate-900 p-4 font-mono text-xs leading-relaxed text-slate-100">
          {log.data.markdown}
        </pre>
      )}
      {log.data && view === "entries" && (
        <div className="space-y-6">
          {log.data.entries.map((e) => (
            <article key={e.version} className="space-y-3 rounded-lg bg-white p-4 ring-1 ring-slate-200">
              <header className="flex flex-wrap items-baseline justify-between gap-2">
                <h2 className="text-base font-semibold">
                  {e.unreleased ? `Unreleased (draft v${e.version})` : `Profile v${e.version}`}
                  {e.approved_at && (
                    <span className="ml-2 text-sm font-normal text-slate-500">
                      {new Date(e.approved_at).toLocaleDateString()}
                    </span>
                  )}
                </h2>
                <span className="text-xs text-slate-500">
                  {e.approved_by && `Approved by ${e.approved_by}`}
                  {e.previous_version && ` · vs v${e.previous_version}`}
                  {e.previous_version && (
                    <Link
                      className="ml-2 text-teal-800 hover:underline"
                      to={`/projects/${projectId}/compare?from=${e.previous_version}&to=${e.version}`}
                    >
                      Compare
                    </Link>
                  )}
                </span>
              </header>
              {e.note && <p className="border-l-2 border-slate-300 pl-3 text-sm italic text-slate-600">{e.note}</p>}
              <p className="text-sm text-slate-700">{e.summary}.</p>
              {!e.initial && <DiffView diff={e.diff} />}
            </article>
          ))}
        </div>
      )}
    </div>
  );
}

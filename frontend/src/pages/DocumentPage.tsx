import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { DocStatus } from "../components/DocumentsCard";
import Markdown from "../components/Markdown";
import { Button, ErrorText, Spinner } from "../components/ui";
import { api, downloadDocument } from "../lib/api";
import type { DocSection } from "../lib/types";

const SECTION_STYLE: Record<DocSection["status"], string> = {
  ok: "bg-emerald-500",
  warning: "bg-amber-400",
  error: "bg-red-500",
};

function SectionChecks({ s }: { s: DocSection }) {
  const [showDraft, setShowDraft] = useState(s.status === "error");
  return (
    <li className="space-y-1.5 py-2.5">
      <div className="flex items-center gap-2">
        <span className={`h-2 w-2 shrink-0 rounded-full ${SECTION_STYLE[s.status]}`} />
        <a href={`#sec-${s.id}`} className="text-sm font-medium hover:underline">
          {s.title}
        </a>
        <span className="ml-auto text-xs text-slate-400">
          {s.kind === "table" ? "table · from profile" : `AI text · ${s.attempts} attempt${s.attempts === 1 ? "" : "s"}`}
        </span>
      </div>
      {s.issues.map((i, n) => (
        <p key={n} className={`pl-4 text-xs ${i.level === "error" ? "text-red-700" : "text-amber-800"}`}>
          {i.message}
        </p>
      ))}
      {s.kind === "prose" && (
        <div className="space-y-1 pl-4 text-xs text-slate-500">
          {s.used_keys.length > 0 && <p>Values used: {s.used_keys.join(", ")}</p>}
          {s.sources.length > 0 && <p>Context: {s.sources.join("; ")}</p>}
          {s.draft && (
            <button className="text-teal-800 hover:underline" onClick={() => setShowDraft((x) => !x)}>
              {showDraft ? "Hide draft" : "Show draft with placeholders"}
            </button>
          )}
          {showDraft && s.draft && (
            <pre className="whitespace-pre-wrap rounded bg-slate-900 p-2 font-mono text-[11px] text-slate-100">{s.draft}</pre>
          )}
        </div>
      )}
    </li>
  );
}

export default function DocumentPage() {
  const { projectId = "", documentId = "" } = useParams();
  const navigate = useNavigate();
  const [view, setView] = useState<"document" | "markdown">("document");
  const [dlError, setDlError] = useState<unknown>(null);
  const doc = useQuery({ queryKey: ["document", documentId], queryFn: () => api.document(documentId) });
  const all = useQuery({ queryKey: ["documents", projectId], queryFn: () => api.documents(projectId) });

  if (doc.isPending) return <Spinner />;
  if (doc.error) return <ErrorText error={doc.error} />;
  const d = doc.data;
  const others = all.data?.filter((x) => x.kind === d.kind) ?? [];
  const tokens = d.sections.reduce((n, s) => n + s.prompt_tokens + s.completion_tokens, 0);

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <Link to={`/projects/${projectId}`} className="text-xs text-slate-500 hover:text-slate-800">
            ← Project
          </Link>
          <h1 className="flex items-center gap-2 text-xl font-semibold">
            {d.title} <span className="text-base font-normal text-slate-500">v{d.version}</span>
            <DocStatus doc={d} />
          </h1>
          <p className="text-sm text-slate-500">
            From approved profile v{d.profile_version} · {d.model ?? "no model"} · prompt v{d.prompt_version} ·{" "}
            {d.seconds}s · {tokens.toLocaleString()} tokens
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          {others.length > 1 && (
            <select
              className="rounded-md border-slate-300 py-1 text-sm ring-1 ring-slate-300"
              value={d.id}
              onChange={(e) => navigate(`/projects/${projectId}/documents/${e.target.value}`)}
            >
              {others.map((o) => (
                <option key={o.id} value={o.id}>
                  v{o.version} · profile v{o.profile_version}
                </option>
              ))}
            </select>
          )}
          <div className="inline-flex rounded-md text-sm ring-1 ring-slate-300">
            {(["document", "markdown"] as const).map((x) => (
              <button
                key={x}
                onClick={() => setView(x)}
                className={`px-3 py-1 first:rounded-l-md last:rounded-r-md ${view === x ? "bg-slate-800 text-white" : "bg-white"}`}
              >
                {x === "document" ? "Document" : "Markdown"}
              </button>
            ))}
          </div>
          <Button variant="secondary" onClick={() => downloadDocument(d.id).catch(setDlError)}>
            Download .md
          </Button>
        </div>
      </div>
      <ErrorText error={dlError} />
      {d.status === "needs_attention" && (
        <p className="rounded-md bg-amber-50 px-3 py-2 text-sm text-amber-900 ring-1 ring-amber-200">
          {d.errors} section{d.errors === 1 ? "" : "s"} did not pass the consistency check and {d.errors === 1 ? "was" : "were"} left
          out. Their drafts are on the right. Regenerate, or fix the profile and approve a new version.
        </p>
      )}

      <div className="grid gap-6 lg:grid-cols-[1fr_340px]">
        <article className="rounded-lg bg-white p-6 ring-1 ring-slate-200">
          {view === "document" ? (
            <Markdown source={d.markdown} />
          ) : (
            <pre className="overflow-auto whitespace-pre-wrap font-mono text-xs leading-relaxed">{d.markdown}</pre>
          )}
        </article>
        <aside className="h-fit rounded-lg bg-white p-4 ring-1 ring-slate-200 lg:sticky lg:top-4">
          <h2 className="text-sm font-semibold">Section checks</h2>
          <p className="mt-0.5 text-xs text-slate-500">
            Tables come straight from the profile. AI text may only name values as placeholders, which are
            filled from the profile and checked.
          </p>
          <ul className="divide-y divide-slate-100">
            {d.sections.map((s) => (
              <SectionChecks key={s.id} s={s} />
            ))}
          </ul>
        </aside>
      </div>
    </div>
  );
}

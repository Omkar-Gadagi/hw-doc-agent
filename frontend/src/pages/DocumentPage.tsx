import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { DocStatus, ReviewBadge } from "../components/DocumentsCard";
import Markdown from "../components/Markdown";
import { Button, ErrorText, Spinner } from "../components/ui";
import { api, exportDocument } from "../lib/api";
import { timeAgo } from "../lib/format";
import { ACTIVE_JOB_STATUSES, type DocSection, type DocumentOut, type ExportFormat, type Job } from "../lib/types";

const SECTION_STYLE: Record<DocSection["status"], string> = {
  ok: "bg-emerald-500",
  warning: "bg-amber-400",
  error: "bg-red-500",
};

const KIND_TEXT: Record<DocSection["kind"], string> = {
  prose: "AI text",
  table: "table · from profile",
  figure: "images · from uploads",
};

const EXPORTS: { format: ExportFormat; label: string }[] = [
  { format: "pdf", label: "PDF" },
  { format: "docx", label: "Word" },
  { format: "html", label: "HTML" },
  { format: "md", label: "Markdown" },
];

const ACTION_TEXT: Record<string, string> = {
  edit: "edited",
  regenerate: "regenerated",
  omit: "left out",
  include: "put back",
  approve: "approved the document",
};

function SectionEditor({ doc, s, onDone }: { doc: DocumentOut; s: DocSection; onDone: () => void }) {
  const queryClient = useQueryClient();
  const [text, setText] = useState(s.draft ?? "");
  const [note, setNote] = useState("");
  const save = useMutation({
    mutationFn: () => api.editSection(doc.id, s.id, text, note),
    onSuccess: (d) => {
      queryClient.setQueryData(["document", doc.id], d);
      onDone();
    },
  });
  return (
    <div className="space-y-1.5 pl-4">
      <textarea
        value={text}
        onChange={(e) => setText(e.target.value)}
        rows={Math.min(14, Math.max(5, text.split("\n").length + 1))}
        className="w-full rounded border-slate-300 font-mono text-[11px] leading-relaxed ring-1 ring-slate-300"
      />
      <p className="text-[11px] text-slate-500">
        Write values as placeholders like <code>{"{{power.input_voltage}}"}</code>. A typed value is accepted only if it
        equals an approved one; anything else must be added to the profile first.
      </p>
      <input
        value={note}
        onChange={(e) => setNote(e.target.value)}
        placeholder="Note for the audit trail (optional)"
        className="w-full rounded border-slate-300 py-1 text-xs ring-1 ring-slate-300"
      />
      <ErrorText error={save.error} />
      <div className="flex gap-2">
        <Button className="text-xs" disabled={save.isPending || !text.trim()} onClick={() => save.mutate()}>
          {save.isPending ? <Spinner className="h-3 w-3" /> : null} Save section
        </Button>
        <Button variant="secondary" className="text-xs" onClick={onDone}>
          Cancel
        </Button>
      </div>
    </div>
  );
}

function SectionItem({ doc, s, job }: { doc: DocumentOut; s: DocSection; job: Job | undefined }) {
  const queryClient = useQueryClient();
  const draft = doc.review_status === "draft";
  const [showDraft, setShowDraft] = useState(false);
  const [mode, setMode] = useState<"none" | "edit" | "regenerate">("none");
  const [instructions, setInstructions] = useState("");
  const omit = useMutation({
    mutationFn: () => api.omitSection(doc.id, s.id, !s.omitted),
    onSuccess: (d) => queryClient.setQueryData(["document", doc.id], d),
  });
  const regen = useMutation({
    mutationFn: () => api.regenerateSection(doc.id, s.id, instructions),
    onSuccess: () => {
      setMode("none");
      setInstructions("");
      queryClient.invalidateQueries({ queryKey: ["jobs", doc.project_id] });
    },
  });
  const noImages = s.kind === "figure" && !s.markdown;

  return (
    <li className={`space-y-1.5 py-2.5 ${s.omitted ? "opacity-60" : ""}`}>
      <div className="flex items-center gap-2">
        <span className={`h-2 w-2 shrink-0 rounded-full ${s.omitted ? "bg-slate-300" : SECTION_STYLE[s.status]}`} />
        <a href={`#sec-${s.id}`} className="text-sm font-medium hover:underline">
          {s.title}
        </a>
        <span className="ml-auto text-right text-xs text-slate-400">
          {s.omitted ? (noImages ? "no images uploaded" : "left out") : KIND_TEXT[s.kind]}
          {s.kind === "prose" && !s.omitted && ` · ${s.attempts} attempt${s.attempts === 1 ? "" : "s"}`}
          {s.revisions > 0 && ` · changed ${s.revisions}×`}
        </span>
      </div>
      {!s.omitted &&
        s.issues.map((i, n) => (
          <p key={n} className={`pl-4 text-xs ${i.level === "error" ? "text-red-700" : "text-amber-800"}`}>
            {i.message}
          </p>
        ))}
      {s.kind === "prose" && !s.omitted && mode === "none" && (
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
      {job && (
        <p className="flex items-center gap-1.5 pl-4 text-xs text-violet-800">
          <Spinner className="h-3 w-3" />
          {job.status === "waiting_for_llm" ? "Waiting for the LLM to rewrite this section" : "Rewriting…"}
        </p>
      )}
      {draft && mode === "edit" && <SectionEditor doc={doc} s={s} onDone={() => setMode("none")} />}
      {draft && mode === "regenerate" && (
        <div className="space-y-1.5 pl-4">
          <input
            value={instructions}
            onChange={(e) => setInstructions(e.target.value)}
            maxLength={600}
            placeholder="What to change (optional), e.g. “mention DIN rail mounting first”"
            className="w-full rounded border-slate-300 py-1 text-xs ring-1 ring-slate-300"
          />
          <ErrorText error={regen.error} />
          <div className="flex gap-2">
            <Button className="text-xs" disabled={regen.isPending} onClick={() => regen.mutate()}>
              Regenerate section
            </Button>
            <Button variant="secondary" className="text-xs" onClick={() => setMode("none")}>
              Cancel
            </Button>
          </div>
        </div>
      )}
      {draft && mode === "none" && !job && (
        <div className="flex flex-wrap gap-3 pl-4 text-xs">
          {s.kind === "prose" && !s.omitted && (
            <>
              <button className="font-medium text-teal-800 hover:underline" onClick={() => setMode("edit")}>
                Edit
              </button>
              <button className="font-medium text-teal-800 hover:underline" onClick={() => setMode("regenerate")}>
                Regenerate
              </button>
            </>
          )}
          {!noImages && (
            <button
              className="font-medium text-slate-600 hover:underline"
              disabled={omit.isPending}
              onClick={() => omit.mutate()}
            >
              {s.omitted ? "Put back" : "Leave out"}
            </button>
          )}
        </div>
      )}
      <ErrorText error={omit.error} />
    </li>
  );
}

function Gate2Banner({ doc }: { doc: DocumentOut }) {
  const queryClient = useQueryClient();
  const [note, setNote] = useState("");
  const approve = useMutation({
    mutationFn: () => api.approveDocument(doc.id, note),
    onSuccess: (d) => {
      queryClient.setQueryData(["document", doc.id], d);
      queryClient.invalidateQueries({ queryKey: ["documents", doc.project_id] });
    },
  });
  const stats = doc.review_stats;

  if (doc.review_status === "approved") {
    return (
      <div className="rounded-lg bg-emerald-50 px-4 py-3 text-sm text-emerald-900 ring-1 ring-emerald-200">
        <p>
          <b>Approved at Gate 2</b> by {doc.approved_by} {doc.approved_at && timeAgo(doc.approved_at)}
          {doc.approval_note && <> · “{doc.approval_note}”</>}. Frozen: generate a new version to change it.
        </p>
        {stats && (
          <p className="mt-1 text-xs text-emerald-800">
            Review effort: {stats.changed_sections} of {stats.prose_sections} AI sections changed · {stats.edits} edit
            {stats.edits === 1 ? "" : "s"}, {stats.regenerations} regeneration{stats.regenerations === 1 ? "" : "s"} ·
            edit distance {stats.edit_distance_pct}% · {stats.omitted_sections} section
            {stats.omitted_sections === 1 ? "" : "s"} left out
          </p>
        )}
      </div>
    );
  }
  if (doc.review_status === "superseded") {
    return (
      <p className="rounded-lg bg-slate-100 px-4 py-3 text-sm text-slate-700 ring-1 ring-slate-200">
        Superseded: a newer version of this document was approved. Approved by {doc.approved_by}
        {doc.approved_at && ` ${timeAgo(doc.approved_at)}`}.
      </p>
    );
  }
  const stale = doc.latest_approved_profile != null && doc.latest_approved_profile !== doc.profile_version;
  const blocked = doc.open_items.length > 0 || stale;
  return (
    <div className="space-y-2 rounded-lg bg-amber-50 px-4 py-3 text-sm text-amber-950 ring-1 ring-amber-200">
      <p>
        <b>Gate 2 review</b> ·{" "}
        {doc.open_items.length > 0
          ? `${doc.open_items.length} section${doc.open_items.length === 1 ? "" : "s"} failed the value check (${doc.open_items.join(", ")}): edit, regenerate or leave ${doc.open_items.length === 1 ? "it" : "them"} out.`
          : "Read the document, edit or regenerate sections that need it, then approve it for export."}
      </p>
      {stale && (
        <p className="text-red-800">
          Written from profile v{doc.profile_version}, but v{doc.latest_approved_profile} is approved now. Generate it
          again from the Documents card.
        </p>
      )}
      <form
        className="flex flex-wrap items-center gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          approve.mutate();
        }}
      >
        <input
          value={note}
          onChange={(e) => setNote(e.target.value)}
          placeholder="Approval note (optional)"
          className="min-w-60 flex-1 rounded border-amber-300 bg-white py-1 text-sm ring-1 ring-amber-300"
        />
        <Button type="submit" disabled={blocked || approve.isPending}>
          {approve.isPending ? <Spinner className="h-3 w-3" /> : null} Approve v{doc.version}
        </Button>
      </form>
      <ErrorText error={approve.error} />
    </div>
  );
}

function History({ doc }: { doc: DocumentOut }) {
  const [open, setOpen] = useState(false);
  if (doc.revisions.length === 0) return null;
  const title = (id: string | null) => doc.sections.find((s) => s.id === id)?.title ?? id;
  return (
    <div className="border-t border-slate-100 pt-3">
      <button className="text-xs font-medium text-teal-800 hover:underline" onClick={() => setOpen((x) => !x)}>
        {open ? "Hide" : "Show"} review history ({doc.revisions.length})
      </button>
      {open && (
        <ul className="mt-2 space-y-1.5 text-xs text-slate-600">
          {doc.revisions.map((r, i) => (
            <li key={i}>
              <span className="text-slate-400">{timeAgo(r.created_at)}</span> · <b>{r.by}</b> {ACTION_TEXT[r.action] ?? r.action}
              {r.section_id && <> “{title(r.section_id)}”</>}
              {r.note && <span className="text-slate-500"> — {r.note}</span>}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export default function DocumentPage() {
  const { projectId = "", documentId = "" } = useParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [view, setView] = useState<"document" | "markdown">("document");
  const [exportError, setExportError] = useState<unknown>(null);
  const [exporting, setExporting] = useState<ExportFormat | null>(null);
  const doc = useQuery({ queryKey: ["document", documentId], queryFn: () => api.document(documentId) });
  const all = useQuery({ queryKey: ["documents", projectId], queryFn: () => api.documents(projectId) });
  const jobs = useQuery({
    queryKey: ["jobs", projectId],
    queryFn: () => api.listJobs(projectId),
    refetchInterval: (q) =>
      q.state.data?.some((j) => j.type === "regenerate_section" && ACTIVE_JOB_STATUSES.includes(j.status)) ? 2000 : false,
  });
  const active = (jobs.data ?? []).filter(
    (j) => j.type === "regenerate_section" && j.payload.document_id === documentId && ACTIVE_JOB_STATUSES.includes(j.status),
  );

  // When a regeneration finishes, reload the document
  const activeCount = useRef(0);
  useEffect(() => {
    if (active.length < activeCount.current) {
      queryClient.invalidateQueries({ queryKey: ["document", documentId] });
    }
    activeCount.current = active.length;
  }, [active.length, documentId, queryClient]);

  if (doc.isPending) return <Spinner />;
  if (doc.error) return <ErrorText error={doc.error} />;
  const d = doc.data;
  const others = all.data?.filter((x) => x.kind === d.kind) ?? [];
  const tokens = d.sections.reduce((n, s) => n + s.prompt_tokens + s.completion_tokens, 0);
  const failedRegen = (jobs.data ?? []).find(
    (j) => j.type === "regenerate_section" && j.payload.document_id === documentId && j.status === "failed",
  );

  async function doExport(format: ExportFormat) {
    setExportError(null);
    setExporting(format);
    try {
      await exportDocument(d.id, format);
    } catch (e) {
      setExportError(e);
    } finally {
      setExporting(null);
    }
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <Link to={`/projects/${projectId}`} className="text-xs text-slate-500 hover:text-slate-800">
            ← Project
          </Link>
          <h1 className="flex flex-wrap items-center gap-2 text-xl font-semibold">
            {d.title} <span className="text-base font-normal text-slate-500">v{d.version}</span>
            <ReviewBadge doc={d} />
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
                  v{o.version} · {o.review_status} · profile v{o.profile_version}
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
        </div>
      </div>

      <Gate2Banner doc={d} />

      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="text-slate-600">Export:</span>
        {EXPORTS.map((x) => (
          <Button key={x.format} variant="secondary" className="text-xs" disabled={!!exporting} onClick={() => doExport(x.format)}>
            {exporting === x.format ? <Spinner className="h-3 w-3" /> : null}
            {x.label}
          </Button>
        ))}
        {d.review_status !== "approved" && (
          <span className="text-xs text-amber-800">Not approved yet: exports are marked DRAFT.</span>
        )}
      </div>
      <ErrorText error={exportError} />
      {failedRegen?.error && <p className="text-xs text-red-700">Last regeneration failed: {failedRegen.error}</p>}

      <div className="grid gap-6 lg:grid-cols-[1fr_360px]">
        <article className="rounded-lg bg-white p-6 ring-1 ring-slate-200">
          {view === "document" ? (
            <Markdown source={d.markdown} />
          ) : (
            <pre className="overflow-auto whitespace-pre-wrap font-mono text-xs leading-relaxed">{d.markdown}</pre>
          )}
        </article>
        <aside className="h-fit space-y-2 rounded-lg bg-white p-4 ring-1 ring-slate-200 lg:sticky lg:top-4">
          <h2 className="text-sm font-semibold">Sections</h2>
          <p className="text-xs text-slate-500">
            Tables and images come straight from the profile and uploads. AI text may only name values as placeholders,
            which are filled from the profile and checked, including your edits.
          </p>
          <ul className="divide-y divide-slate-100">
            {d.sections.map((s) => (
              <SectionItem
                key={s.id}
                doc={d}
                s={s}
                job={active.find((j) => j.payload.section_id === s.id)}
              />
            ))}
          </ul>
          <History doc={d} />
        </aside>
      </div>
    </div>
  );
}

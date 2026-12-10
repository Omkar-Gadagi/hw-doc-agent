import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { Link } from "react-router";
import { api } from "../lib/api";
import { ACTIVE_JOB_STATUSES } from "../lib/types";
import { Button, Spinner } from "./ui";

type State = "done" | "current" | "todo";

interface Step {
  title: string;
  hint: string;
  state: State;
}

/** The whole flow on one line: where the project is, and the one thing to do next. */
export default function WorkflowGuide({ projectId }: { projectId: string }) {
  const queryClient = useQueryClient();
  const files = useQuery({ queryKey: ["files", projectId], queryFn: () => api.listFiles(projectId) });
  const versions = useQuery({ queryKey: ["profile-versions", projectId], queryFn: () => api.profileVersions(projectId) });
  const docs = useQuery({ queryKey: ["documents", projectId], queryFn: () => api.documents(projectId) });
  const kinds = useQuery({ queryKey: ["document-kinds"], queryFn: api.documentKinds, staleTime: Infinity });
  const jobs = useQuery({ queryKey: ["jobs", projectId], queryFn: () => api.listJobs(projectId) });
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["jobs", projectId] });
  // One click reads everything: the files now, then the photos with the vision model
  // (which reads the files again with what the photos show).
  const extract = useMutation({
    mutationFn: async () => {
      await api.createJob(projectId, "extract_profile");
      const photos = files.data?.some((f) => ["product_image", "pcb_image"].includes(f.kind));
      if (photos) await api.createJob(projectId, "analyze_images");
    },
    onSuccess: refresh,
  });
  const analyze = useMutation({ mutationFn: () => api.createJob(projectId, "analyze_images"), onSuccess: refresh });
  const generateAll = useMutation({
    mutationFn: async (list: string[]) => {
      for (const k of list) await api.generateDocument(projectId, k);
    },
    onSuccess: refresh,
  });

  if (files.isPending || versions.isPending || docs.isPending || kinds.isPending) return null;

  const nFiles = files.data?.length ?? 0;
  const latest = versions.data?.[0];
  const approved = versions.data?.find((v) => v.status === "approved");
  const pendingImages = latest?.stats.files_pending_ai ?? 0;
  const allKinds = kinds.data ?? [];
  const current = (kind: string) =>
    docs.data?.find((d) => d.kind === kind && approved && d.profile_version === approved.version && d.review_status !== "superseded");
  const missing = allKinds.filter((k) => !current(k.kind)).map((k) => k.kind);
  const unapproved = allKinds.map((k) => current(k.kind)).filter((d) => d && d.review_status !== "approved");
  const busy = jobs.data?.find((j) => ACTIVE_JOB_STATUSES.includes(j.status));

  const done = [
    nFiles > 0,
    !!latest && pendingImages === 0,
    !!approved && latest?.status === "approved",
    !!approved && missing.length === 0,
    !!approved && missing.length === 0 && unapproved.length === 0,
  ];
  const at = done.findIndex((d) => !d);
  const steps: Step[] = [
    { title: "Upload files", hint: "BOM, pin map, spec sheet, datasheets, firmware config, photos" },
    { title: "Read files", hint: "Extract every value with its source; photos go to the vision model" },
    { title: "Check facts", hint: "Gate 1: answer the open items and engineering questions once, then approve" },
    { title: "Write documents", hint: "The AI drafts Datasheet, Pin & Wiring, Quick Start" },
    { title: "Check documents", hint: "Gate 2: edit or regenerate sections, then approve" },
    { title: "Export", hint: "PDF, Word or HTML" },
  ].map((s, i) => ({ ...s, state: at === -1 || i < at ? "done" : i === at ? "current" : "todo" }));
  if (at === -1) steps[5].state = "current";

  let action: ReactNode = null;
  let say = "";
  if (busy) {
    say = busy.status === "waiting_for_llm" ? "Waiting for the AI model to come online…" : `Working: ${busy.message || busy.type}…`;
    action = <Spinner />;
  } else if (at === 0) {
    say = "Start by dropping the board's files into Source files below.";
  } else if (at === 1) {
    if (latest && pendingImages > 0) {
      say = `${pendingImages} image or scanned file${pendingImages === 1 ? " is" : "s are"} waiting for the vision model.`;
      action = <Button onClick={() => analyze.mutate()}>Read images</Button>;
    } else {
      say = "Read all files and photos into one fact sheet. Every value keeps the file and row it came from.";
      action = <Button onClick={() => extract.mutate()}>Read files</Button>;
    }
  } else if (at === 2) {
    const open = latest?.stats.open_items ?? 0;
    say = open
      ? `${open} value${open === 1 ? "" : "s"} need${open === 1 ? "s" : ""} your decision before the facts can be approved.`
      : "Nothing blocking. Look over the values and engineering checks, then approve.";
    action = (
      <Link to={`/projects/${projectId}/profile`}>
        <Button>Review facts →</Button>
      </Link>
    );
  } else if (at === 3) {
    say = `Write ${missing.length === allKinds.length ? "all three documents" : `the remaining ${missing.length}`} from the approved facts (profile v${approved?.version}).`;
    action = <Button onClick={() => generateAll.mutate(missing)}>Write documents</Button>;
  } else if (at === 4) {
    const next = unapproved[0];
    say = `${unapproved.length} document${unapproved.length === 1 ? "" : "s"} to review and approve.`;
    action = next ? (
      <Link to={`/projects/${projectId}/documents/${next.id}`}>
        <Button>Review {allKinds.find((k) => k.kind === next.kind)?.title ?? "document"} →</Button>
      </Link>
    ) : null;
  } else {
    say = "All documents are approved. Open one to download PDF, Word or HTML.";
  }

  return (
    <div className="rounded-xl bg-white p-4 shadow-sm ring-1 ring-slate-200">
      <ol className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
        {steps.map((s, i) => (
          <li
            key={s.title}
            title={s.hint}
            className={`rounded-lg px-3 py-2 text-sm ring-1 ${
              s.state === "done"
                ? "bg-teal-50 text-teal-900 ring-teal-200"
                : s.state === "current"
                  ? "bg-amber-50 font-medium text-amber-900 ring-2 ring-amber-400"
                  : "bg-slate-50 text-slate-500 ring-slate-200"
            }`}
          >
            <span className="mr-1.5 inline-flex h-5 w-5 items-center justify-center rounded-full bg-white text-xs ring-1 ring-current">
              {s.state === "done" ? "✓" : i + 1}
            </span>
            {s.title}
          </li>
        ))}
      </ol>
      <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-slate-700">
          <span className="font-semibold">Next: </span>
          {say}
        </p>
        {action}
      </div>
      {(extract.error || analyze.error || generateAll.error) && (
        <p className="mt-1 text-sm text-red-700">{String(extract.error ?? analyze.error ?? generateAll.error)}</p>
      )}
    </div>
  );
}

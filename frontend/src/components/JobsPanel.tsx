import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import { timeAgo } from "../lib/format";
import { ACTIVE_JOB_STATUSES, type Job, type JobStatus } from "../lib/types";
import { Button, ErrorText, Spinner } from "./ui";

// Started from their own UI (they need a payload), not from the generic buttons.
const PAYLOAD_JOBS = ["generate_document", "analyze_images"];

const STATUS_STYLE: Record<JobStatus, string> = {
  queued: "bg-slate-100 text-slate-700",
  waiting_for_llm: "bg-amber-50 text-amber-800",
  running: "bg-sky-50 text-sky-800",
  succeeded: "bg-emerald-50 text-emerald-800",
  failed: "bg-red-50 text-red-800",
  cancelled: "bg-slate-100 text-slate-500",
};

// What each job is, in the words of the step bar.
const JOB_NAME: Record<string, string> = {
  extract_profile: "Read files",
  analyze_images: "Read images",
  generate_document: "Write document",
  regenerate_section: "Rewrite a section",
  file_inventory: "List files",
  llm_ping: "Test the AI model",
};

const STATUS_LABEL: Record<JobStatus, string> = {
  queued: "queued",
  waiting_for_llm: "waiting for LLM",
  running: "running",
  succeeded: "done",
  failed: "failed",
  cancelled: "cancelled",
};

function JobRow({ job }: { job: Job }) {
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const active = ACTIVE_JOB_STATUSES.includes(job.status);
  const cancel = useMutation({
    mutationFn: () => api.cancelJob(job.id),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["jobs", job.project_id] }),
  });

  return (
    <li className="py-2.5">
      <div className="flex items-center gap-2">
        <span className={`rounded px-1.5 py-0.5 text-xs font-medium ${STATUS_STYLE[job.status]}`}>
          {STATUS_LABEL[job.status]}
        </span>
        <span className="text-sm">{JOB_NAME[job.type] ?? job.type}</span>
        <span className="ml-auto text-xs text-slate-500">{timeAgo(job.created_at)}</span>
        {active && (
          <Button variant="ghost" className="text-xs" onClick={() => cancel.mutate()} disabled={cancel.isPending}>
            Cancel
          </Button>
        )}
        {(job.result || job.error) && (
          <Button variant="ghost" className="text-xs" onClick={() => setOpen((o) => !o)}>
            {open ? "Hide" : "Details"}
          </Button>
        )}
      </div>
      {job.status === "running" && (
        <div className="mt-1.5 h-1 overflow-hidden rounded-full bg-slate-200">
          <div className="h-full bg-sky-600 transition-all" style={{ width: `${job.progress}%` }} />
        </div>
      )}
      {job.message && <p className="mt-1 text-xs text-slate-600">{job.message}</p>}
      {open && (
        <pre className="mt-2 max-h-64 overflow-auto rounded bg-slate-900 p-3 font-mono text-xs text-slate-100">
          {job.error ? job.error + "\n\n" : ""}
          {job.result ? JSON.stringify(job.result, null, 2) : ""}
        </pre>
      )}
    </li>
  );
}

export default function JobsPanel({ projectId }: { projectId: string }) {
  const queryClient = useQueryClient();
  const jobTypes = useQuery({ queryKey: ["job-types"], queryFn: api.jobTypes, staleTime: Infinity });
  const jobs = useQuery({
    queryKey: ["jobs", projectId],
    queryFn: () => api.listJobs(projectId),
    // Poll every 3 s while anything is still in progress.
    refetchInterval: (q) => (q.state.data?.some((j) => ACTIVE_JOB_STATUSES.includes(j.status)) ? 3000 : false),
  });
  const start = useMutation({
    mutationFn: (type: string) => api.createJob(projectId, type),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["jobs", projectId] }),
  });

  // When a document is generated, refresh the document list.
  const lastDoc = jobs.data?.find((j) => j.type === "generate_document" && j.status === "succeeded")?.id;
  const seenDoc = useRef(lastDoc);
  useEffect(() => {
    if (lastDoc && lastDoc !== seenDoc.current) queryClient.invalidateQueries({ queryKey: ["documents", projectId] });
    seenDoc.current = lastDoc;
  }, [lastDoc, projectId, queryClient]);

  // When an extraction finishes, refresh the profile views.
  const lastExtract = jobs.data?.find((j) => j.type === "extract_profile" && j.status === "succeeded")?.id;
  const seenExtract = useRef(lastExtract);
  useEffect(() => {
    if (lastExtract && lastExtract !== seenExtract.current) {
      queryClient.invalidateQueries({ queryKey: ["profile-versions", projectId] });
      queryClient.invalidateQueries({ queryKey: ["profile-version", projectId] });
      queryClient.invalidateQueries({ queryKey: ["image-analyses", projectId] });
      queryClient.invalidateQueries({ queryKey: ["changelog", projectId] });
    }
    seenExtract.current = lastExtract;
  }, [lastExtract, projectId, queryClient]);

  const [all, setAll] = useState(false);
  const shown = all ? jobs.data : jobs.data?.slice(0, 5);
  return (
    <div className="space-y-3">
      <ErrorText error={start.error ?? jobs.error} />
      {jobs.isPending && <Spinner />}
      {jobs.data?.length === 0 && <p className="text-sm text-slate-500">Nothing has run yet.</p>}
      <ul className="divide-y divide-slate-100">
        {shown?.map((j) => <JobRow key={j.id} job={j} />)}
      </ul>
      {(jobs.data?.length ?? 0) > 5 && (
        <button className="text-xs text-slate-500 underline" onClick={() => setAll((a) => !a)}>
          {all ? "Show fewer" : `Show all ${jobs.data?.length}`}
        </button>
      )}
      <details className="text-xs text-slate-500">
        <summary className="cursor-pointer">Developer tools</summary>
      <div className="mt-2 flex flex-wrap gap-2">
        {jobTypes.data?.filter((t) => !PAYLOAD_JOBS.includes(t.type)).map((t) => (
          <Button
            key={t.type}
            variant="secondary"
            title={t.description}
            onClick={() => start.mutate(t.type)}
            disabled={start.isPending}
          >
            Run {t.type}
            {t.requires_llm && <span className="rounded bg-violet-100 px-1 text-[10px] text-violet-800">LLM</span>}
          </Button>
        ))}
      </div>
      </details>
    </div>
  );
}

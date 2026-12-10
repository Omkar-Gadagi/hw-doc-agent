import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router";
import { api } from "../lib/api";
import { timeAgo } from "../lib/format";
import { ACTIVE_JOB_STATUSES } from "../lib/types";
import { Button, Card, ErrorText, Spinner } from "./ui";

const IMAGE_KINDS = ["product_image", "pcb_image"];

/** Read images (and scanned PDFs) with the vision model; a new extraction follows. */
function VisionRow({ projectId, pendingInProfile }: { projectId: string; pendingInProfile: number }) {
  const queryClient = useQueryClient();
  const files = useQuery({ queryKey: ["files", projectId], queryFn: () => api.listFiles(projectId) });
  const analyses = useQuery({ queryKey: ["image-analyses", projectId], queryFn: () => api.imageAnalyses(projectId) });
  const jobs = useQuery({ queryKey: ["jobs", projectId], queryFn: () => api.listJobs(projectId) });
  const llm = useQuery({ queryKey: ["llm-status"], queryFn: api.llmStatus, refetchInterval: 30_000 });
  const run = useMutation({
    mutationFn: (force: boolean) => api.createJob(projectId, "analyze_images", { force }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["jobs", projectId] }),
  });
  const images = files.data?.filter((f) => IMAGE_KINDS.includes(f.kind)).length ?? 0;
  if (images === 0 && pendingInProfile === 0) return null;

  const job = jobs.data?.find((j) => j.type === "analyze_images" && ACTIVE_JOB_STATUSES.includes(j.status));
  const ok = analyses.data?.filter((a) => a.status === "ok" && a.current).length ?? 0;
  const failed = analyses.data?.filter((a) => a.status === "failed") ?? [];
  const vision = llm.data?.vision;
  return (
    <div className="space-y-1 border-t border-slate-100 pt-3">
      <div className="flex items-center gap-2">
        <span className="text-sm">
          Images: {ok} read
          {pendingInProfile > 0 && <span className="text-amber-700"> · {pendingInProfile} waiting</span>}
        </span>
        <Button
          variant="secondary"
          className="ml-auto text-xs"
          disabled={!!job || run.isPending}
          title="Read product / PCB images and scanned PDFs with the vision model"
          onClick={() => run.mutate(ok > 0 && pendingInProfile === 0)}
        >
          {job && <Spinner className="h-3 w-3" />}
          {job
            ? job.status === "waiting_for_llm"
              ? "Waiting for vision model"
              : `Reading… ${job.progress}%`
            : ok > 0 && pendingInProfile === 0
              ? "Read images again"
              : "Read images"}
        </Button>
      </div>
      {vision && !vision.configured && (
        <p className="text-xs text-slate-500">Set VLM_BASE_URL and VLM_MODEL to read images.</p>
      )}
      {vision?.configured && !vision.available && (
        <p className="text-xs text-slate-500">The vision model is offline: a request waits until it is back.</p>
      )}
      {failed.map((a) => (
        <p key={a.file_id} className="text-xs text-red-700" title={a.error ?? ""}>
          {a.file_name}: the model's answer could not be used
        </p>
      ))}
      <ErrorText error={run.error} />
    </div>
  );
}

export default function ProfileCard({ projectId, hasFiles }: { projectId: string; hasFiles: boolean }) {
  const queryClient = useQueryClient();
  const versions = useQuery({ queryKey: ["profile-versions", projectId], queryFn: () => api.profileVersions(projectId) });
  const extract = useMutation({
    mutationFn: () => api.createJob(projectId, "extract_profile"),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["jobs", projectId] }),
  });
  const latest = versions.data?.[0];
  const s = latest?.stats;
  const approved = versions.data?.find((v) => v.status === "approved");

  return (
    <Card
      title="Facts (hardware profile)"
      actions={
        latest && (
          <Button
            variant="secondary"
            title="Read every file again (after you add, replace or delete files)"
            onClick={() => extract.mutate()}
            disabled={!hasFiles || extract.isPending}
          >
            Read files again
          </Button>
        )
      }
    >
      <ErrorText error={extract.error ?? versions.error} />
      {!latest ? (
        <p className="text-sm text-slate-500">
          {hasFiles
            ? "Use “Read files” in the steps above: every value keeps the file and row it came from."
            : "Upload files first."}
        </p>
      ) : (
        <div className="space-y-3">
          <p className="text-sm text-slate-600">
            Version {latest.version} ·{" "}
            <span
              className={
                latest.status === "approved"
                  ? "font-medium text-teal-800"
                  : s?.open_items
                    ? "font-medium text-amber-800"
                    : "font-medium text-slate-700"
              }
            >
              {latest.status === "draft"
                ? s?.open_items
                  ? `draft, ${s.open_items} open item${s.open_items === 1 ? "" : "s"}`
                  : "draft, ready to approve"
                : latest.status}
            </span>{" "}
            · {timeAgo(latest.created_at)}
          </p>
          {approved && approved.version !== latest.version && (
            <p className="text-xs text-slate-500">Approved: v{approved.version}</p>
          )}
          {s && (
            <ul className="grid grid-cols-2 gap-x-4 gap-y-1 text-sm">
              <li>{s.fields_total} fields</li>
              <li className={s.open_items ? "text-red-700" : ""}>{s.open_items} open items</li>
              <li>{s.pins} pins</li>
              <li>{s.bom_parts} BOM parts</li>
              <li>{s.interfaces} interfaces</li>
              <li>{s.fields_approved + s.fields_edited} approved/edited</li>
            </ul>
          )}
          <div className="flex flex-wrap gap-x-4 gap-y-1 text-sm font-medium">
            <Link to={`/projects/${projectId}/profile`} className="text-teal-800 hover:underline">
              {latest.status === "draft" ? "Check facts →" : "Open facts →"}
            </Link>
            {(versions.data?.length ?? 0) > 1 && (
              <Link to={`/projects/${projectId}/compare`} className="text-teal-800 hover:underline">
                Compare
              </Link>
            )}
            <Link to={`/projects/${projectId}/changelog`} className="text-teal-800 hover:underline">
              Change Log
            </Link>
          </div>
        </div>
      )}
      {hasFiles && <VisionRow projectId={projectId} pendingInProfile={s?.files_pending_ai ?? 0} />}
    </Card>
  );
}

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router";
import { api } from "../lib/api";
import { timeAgo } from "../lib/format";
import { ACTIVE_JOB_STATUSES, type DocumentSummary } from "../lib/types";
import { Button, Card, ErrorText, Spinner } from "./ui";

export function DocStatus({ doc }: { doc: Pick<DocumentSummary, "status" | "errors" | "warnings"> }) {
  return doc.status === "ready" ? (
    <span className="rounded bg-emerald-50 px-1.5 py-0.5 text-xs font-medium text-emerald-800">
      ready{doc.warnings ? ` · ${doc.warnings} note${doc.warnings === 1 ? "" : "s"}` : ""}
    </span>
  ) : (
    <span className="rounded bg-amber-50 px-1.5 py-0.5 text-xs font-medium text-amber-800">
      needs attention · {doc.errors} error{doc.errors === 1 ? "" : "s"}
    </span>
  );
}

export function ReviewBadge({ doc }: { doc: Pick<DocumentSummary, "review_status"> }) {
  const style = {
    draft: "bg-slate-100 text-slate-700",
    approved: "bg-teal-700 text-white",
    superseded: "bg-slate-100 text-slate-500",
  }[doc.review_status];
  const text = { draft: "draft · Gate 2", approved: "approved", superseded: "superseded" }[doc.review_status];
  return <span className={`rounded px-1.5 py-0.5 text-xs font-medium ${style}`}>{text}</span>;
}

export default function DocumentsCard({ projectId }: { projectId: string }) {
  const queryClient = useQueryClient();
  const kinds = useQuery({ queryKey: ["document-kinds"], queryFn: api.documentKinds, staleTime: Infinity });
  const docs = useQuery({ queryKey: ["documents", projectId], queryFn: () => api.documents(projectId) });
  const versions = useQuery({ queryKey: ["profile-versions", projectId], queryFn: () => api.profileVersions(projectId) });
  const jobs = useQuery({ queryKey: ["jobs", projectId], queryFn: () => api.listJobs(projectId) });
  const llm = useQuery({ queryKey: ["llm-status"], queryFn: api.llmStatus, refetchInterval: 30_000 });
  const generate = useMutation({
    mutationFn: (kind: string) => api.generateDocument(projectId, kind),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["jobs", projectId] }),
  });

  const approved = versions.data?.find((v) => v.status === "approved");
  const pending = (kind: string) =>
    jobs.data?.find(
      (j) => j.type === "generate_document" && j.payload.kind === kind && ACTIVE_JOB_STATUSES.includes(j.status),
    );

  return (
    <Card
      title="Documents"
      actions={
        <Link to={`/projects/${projectId}/changelog`} className="text-xs font-medium text-teal-800 hover:underline">
          Change Log →
        </Link>
      }
    >
      <ErrorText error={generate.error ?? docs.error ?? kinds.error} />
      {!approved ? (
        <p className="text-sm text-slate-500">Approve a hardware profile at Gate 1 to generate documents.</p>
      ) : (
        <div className="space-y-3">
          <p className="text-xs text-slate-500">
            From approved profile v{approved.version}.{" "}
            {llm.data && !llm.data.text.available && "The LLM is offline: new requests wait until it is back."}
          </p>
          {kinds.isPending && <Spinner />}
          <ul className="divide-y divide-slate-100">
            {kinds.data?.map((k) => {
              const latest = docs.data?.find((d) => d.kind === k.kind);
              const released = docs.data?.find((d) => d.kind === k.kind && d.review_status === "approved");
              const job = pending(k.kind);
              return (
                <li key={k.kind} className="space-y-1 py-2.5">
                  <div className="flex items-center gap-2">
                    <span className="text-sm font-medium">{k.title}</span>
                    <Button
                      variant="secondary"
                      className="ml-auto text-xs"
                      disabled={!!job || generate.isPending}
                      onClick={() => generate.mutate(k.kind)}
                    >
                      {job ? <Spinner className="h-3 w-3" /> : null}
                      {job ? (job.status === "waiting_for_llm" ? "Waiting for LLM" : "Writing…") : latest ? "Regenerate" : "Generate"}
                    </Button>
                  </div>
                  {job?.status === "running" && (
                    <p className="text-xs text-slate-500">
                      {job.message} ({job.progress}%)
                    </p>
                  )}
                  {latest && (
                    <div className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
                      <Link
                        to={`/projects/${projectId}/documents/${latest.id}`}
                        className="font-medium text-teal-800 hover:underline"
                      >
                        v{latest.version} →
                      </Link>
                      <ReviewBadge doc={latest} />
                      <DocStatus doc={latest} />
                      <span>
                        profile v{latest.profile_version} · {timeAgo(latest.created_at)}
                      </span>
                      {approved.version !== latest.profile_version && (
                        <span className="text-amber-700">profile changed since</span>
                      )}
                    </div>
                  )}
                  {released && released.id !== latest?.id && (
                    <p className="text-xs text-slate-500">
                      Released:{" "}
                      <Link
                        to={`/projects/${projectId}/documents/${released.id}`}
                        className="font-medium text-teal-800 hover:underline"
                      >
                        v{released.version} →
                      </Link>
                    </p>
                  )}
                </li>
              );
            })}
          </ul>
        </div>
      )}
    </Card>
  );
}

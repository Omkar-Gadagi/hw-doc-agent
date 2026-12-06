import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router";
import { api } from "../lib/api";
import { timeAgo } from "../lib/format";
import { Button, Card, ErrorText } from "./ui";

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
      title="Hardware profile"
      actions={
        <Button onClick={() => extract.mutate()} disabled={!hasFiles || extract.isPending}>
          {latest ? "Re-extract" : "Extract profile"}
        </Button>
      }
    >
      <ErrorText error={extract.error ?? versions.error} />
      {!latest ? (
        <p className="text-sm text-slate-500">
          {hasFiles
            ? "Read every uploaded file into one Hardware_Profile with a source for each value."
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
              {latest.status === "draft" ? "Review profile →" : "Open profile →"}
            </Link>
            {(versions.data?.length ?? 0) > 1 && (
              <Link to={`/projects/${projectId}/compare`} className="text-teal-800 hover:underline">
                Compare
              </Link>
            )}
            <Link to={`/projects/${projectId}/changelog`} className="text-teal-800 hover:underline">
              Change Log
            </Link>
            <Link to={`/projects/${projectId}/precedence`} className="text-slate-600 hover:underline">
              Precedence
            </Link>
          </div>
        </div>
      )}
    </Card>
  );
}

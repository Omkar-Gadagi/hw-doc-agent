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
            Version {latest.version} ({latest.status}) · {timeAgo(latest.created_at)}
          </p>
          {s && (
            <ul className="grid grid-cols-2 gap-x-4 gap-y-1 text-sm">
              <li>{s.fields_total} fields</li>
              <li className={s.fields_conflict ? "text-red-700" : ""}>{s.fields_conflict} conflicts</li>
              <li className={s.fields_missing ? "text-amber-700" : ""}>{s.fields_missing} missing</li>
              <li>{s.pins} pins</li>
              <li>{s.bom_parts} BOM parts</li>
              <li>{s.interfaces} interfaces</li>
            </ul>
          )}
          <Link
            to={`/projects/${projectId}/profile`}
            className="inline-block text-sm font-medium text-teal-800 hover:underline"
          >
            Open profile →
          </Link>
        </div>
      )}
    </Card>
  );
}

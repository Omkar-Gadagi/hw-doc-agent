import { useQuery } from "@tanstack/react-query";
import { Link, useParams, useSearchParams } from "react-router";
import DiffView from "../components/DiffView";
import { ErrorText, Spinner } from "../components/ui";
import { api } from "../lib/api";

export default function ComparePage() {
  const { projectId = "" } = useParams();
  const [search, setSearch] = useSearchParams();
  const versions = useQuery({ queryKey: ["profile-versions", projectId], queryFn: () => api.profileVersions(projectId) });
  const list = versions.data ?? [];
  const to = Number(search.get("to")) || list[0]?.version;
  const from = Number(search.get("from")) || list[1]?.version || to;
  const diff = useQuery({
    queryKey: ["diff", projectId, from, to],
    queryFn: () => api.diff(projectId, from!, to!),
    enabled: from != null && to != null,
  });

  const picker = (label: string, value: number | undefined, key: "from" | "to") => (
    <label className="flex items-center gap-1.5 text-sm text-slate-600">
      {label}
      <select
        className="rounded-md border border-slate-300 bg-white px-2 py-1.5 text-sm"
        value={value ?? ""}
        onChange={(e) => setSearch({ from: String(from), to: String(to), [key]: e.target.value })}
      >
        {list.map((v) => (
          <option key={v.version} value={v.version}>
            v{v.version} ({v.status})
          </option>
        ))}
      </select>
    </label>
  );

  return (
    <div className="space-y-5">
      <div>
        <Link to={`/projects/${projectId}/profile`} className="text-xs text-slate-500 hover:text-slate-800">
          ← Hardware profile
        </Link>
        <h1 className="text-xl font-semibold">Compare profile versions</h1>
        <p className="text-sm text-slate-500">
          Reviewed values (Gate 1 decisions applied). Numbers are compared in canonical units, so “12 V” and “12000 mV” are equal.
        </p>
      </div>
      {versions.isPending && <Spinner />}
      {list.length < 2 && !versions.isPending && (
        <p className="text-sm text-slate-600">Only one version so far. Use “Read files again” on the project page after changing files, then compare.</p>
      )}
      {list.length >= 2 && (
        <div className="flex flex-wrap items-center gap-4">
          {picker("From", from, "from")}
          <span className="text-slate-400">→</span>
          {picker("To", to, "to")}
          {diff.data && (
            <span className="text-sm text-slate-600">
              {diff.data.changes} change{diff.data.changes === 1 ? "" : "s"}
            </span>
          )}
        </div>
      )}
      <ErrorText error={versions.error ?? diff.error} />
      {diff.isFetching && <Spinner />}
      {diff.data && list.length >= 2 && <DiffView diff={diff.data.diff} />}
    </div>
  );
}

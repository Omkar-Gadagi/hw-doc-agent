import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router";
import { Button, Card, ErrorText, Spinner } from "../components/ui";
import { api } from "../lib/api";
import { timeAgo } from "../lib/format";

export default function ProjectsPage() {
  const projects = useQuery({ queryKey: ["projects"], queryFn: api.listProjects });
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");

  const create = useMutation({
    mutationFn: () => api.createProject(name, description),
    onSuccess: (p) => {
      queryClient.invalidateQueries({ queryKey: ["projects"] });
      navigate(`/projects/${p.id}`);
    },
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    if (name.trim()) create.mutate();
  }

  return (
    <div className="grid gap-6 lg:grid-cols-[1fr_320px]">
      <div>
        <h1 className="mb-4 text-xl font-semibold">Projects</h1>
        {projects.isPending && <Spinner />}
        <ErrorText error={projects.error} />
        {projects.data?.length === 0 && (
          <p className="rounded-lg border border-dashed border-slate-300 p-8 text-center text-sm text-slate-500">
            No projects yet. Create one for each hardware product you want to document.
          </p>
        )}
        <ul className="space-y-2">
          {projects.data?.map((p) => (
            <li key={p.id}>
              <Link
                to={`/projects/${p.id}`}
                className="block rounded-lg bg-white px-4 py-3 ring-1 ring-slate-200 transition hover:ring-teal-600"
              >
                <div className="flex items-baseline justify-between gap-3">
                  <span className="font-medium">{p.name}</span>
                  <span className="shrink-0 text-xs text-slate-500">updated {timeAgo(p.updated_at)}</span>
                </div>
                {p.description && <p className="mt-0.5 line-clamp-1 text-sm text-slate-600">{p.description}</p>}
                <p className="mt-1 text-xs text-slate-500">
                  {p.file_count} {p.file_count === 1 ? "file" : "files"}
                </p>
              </Link>
            </li>
          ))}
        </ul>
      </div>

      <Card title="New project">
        <form onSubmit={submit} className="space-y-3">
          <label className="block text-sm">
            <span className="text-slate-700">Product name</span>
            <input
              className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm focus:border-teal-600 focus:outline-none"
              placeholder="e.g. RS485 Industrial Gateway"
              value={name}
              onChange={(e) => setName(e.target.value)}
              maxLength={200}
              required
            />
          </label>
          <label className="block text-sm">
            <span className="text-slate-700">Description</span>
            <textarea
              className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm focus:border-teal-600 focus:outline-none"
              rows={3}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
            />
          </label>
          <ErrorText error={create.error} />
          <Button type="submit" disabled={create.isPending || !name.trim()} className="w-full">
            {create.isPending ? "Creating…" : "Create project"}
          </Button>
        </form>
      </Card>
    </div>
  );
}

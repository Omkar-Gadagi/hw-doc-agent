import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "react-router";
import DocumentsCard from "../components/DocumentsCard";
import FilesTable from "../components/FilesTable";
import JobsPanel from "../components/JobsPanel";
import ProfileCard from "../components/ProfileCard";
import UploadZone from "../components/UploadZone";
import WorkflowGuide from "../components/WorkflowGuide";
import { Button, Card, ErrorText, Spinner } from "../components/ui";
import { api } from "../lib/api";
import { formatBytes } from "../lib/format";

export default function ProjectPage() {
  const { projectId = "" } = useParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const project = useQuery({ queryKey: ["project", projectId], queryFn: () => api.getProject(projectId) });
  const files = useQuery({ queryKey: ["files", projectId], queryFn: () => api.listFiles(projectId) });

  const remove = useMutation({
    mutationFn: () => api.deleteProject(projectId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["projects"] });
      navigate("/");
    },
  });

  if (project.isPending) return <Spinner />;
  if (project.error) return <ErrorText error={project.error} />;

  const totalBytes = files.data?.reduce((n, f) => n + f.size_bytes, 0) ?? 0;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <Link to="/" className="text-xs text-slate-500 hover:text-slate-800">
            ← Projects
          </Link>
          <h1 className="text-xl font-semibold">{project.data.name}</h1>
          {project.data.description && <p className="mt-0.5 text-sm text-slate-600">{project.data.description}</p>}
        </div>
        <Button
          variant="danger"
          disabled={remove.isPending}
          onClick={() => {
            if (confirm(`Delete "${project.data.name}" and all its files? This cannot be undone.`)) remove.mutate();
          }}
        >
          Delete project
        </Button>
      </div>
      <ErrorText error={remove.error} />
      <WorkflowGuide projectId={projectId} />

      <div className="grid gap-6 lg:grid-cols-[1fr_380px]">
        <Card
          title="Source files"
          actions={
            files.data && (
              <span className="text-xs text-slate-500">
                {files.data.length} files · {formatBytes(totalBytes)}
              </span>
            )
          }
        >
          <div className="space-y-5">
            <UploadZone projectId={projectId} />
            {files.isPending ? <Spinner /> : <FilesTable projectId={projectId} files={files.data ?? []} />}
            <ErrorText error={files.error} />
          </div>
        </Card>

        <div className="space-y-6">
          <ProfileCard projectId={projectId} hasFiles={(files.data?.length ?? 0) > 0} />
          <DocumentsCard projectId={projectId} />
          <Card title="Activity">
            <JobsPanel projectId={projectId} />
          </Card>
        </div>
      </div>
    </div>
  );
}

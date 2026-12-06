import type {
  FileKind,
  Job,
  JobType,
  LlmStatus,
  ProfileVersion,
  ProfileVersionSummary,
  Project,
  ProjectFile,
  ProjectSummary,
  UploadResult,
} from "./types";

const TOKEN_KEY = "hwdoc.token";

export const tokenStore = {
  get(): string | null {
    try {
      return localStorage.getItem(TOKEN_KEY);
    } catch {
      return null;
    }
  },
  set(token: string | null) {
    try {
      if (token) localStorage.setItem(TOKEN_KEY, token);
      else localStorage.removeItem(TOKEN_KEY);
    } catch {
      /* storage unavailable: token lives only in memory via AuthProvider */
    }
  },
};

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

let onUnauthorized: () => void = () => {};
export function setUnauthorizedHandler(fn: () => void) {
  onUnauthorized = fn;
}

async function errorFrom(resp: Response): Promise<ApiError> {
  let message = `${resp.status} ${resp.statusText}`;
  try {
    const body = await resp.json();
    if (typeof body.detail === "string") message = body.detail;
    else if (Array.isArray(body.detail)) message = body.detail.map((d: { msg: string }) => d.msg).join("; ");
  } catch {
    /* not JSON */
  }
  return new ApiError(resp.status, message);
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  const token = tokenStore.get();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (init.body && !(init.body instanceof FormData)) headers.set("Content-Type", "application/json");

  const resp = await fetch(`/api${path}`, { ...init, headers });
  if (resp.status === 401 && path !== "/auth/login") onUnauthorized();
  if (!resp.ok) throw await errorFrom(resp);
  if (resp.status === 204) return undefined as T;
  return resp.json() as Promise<T>;
}

const json = (body: unknown) => JSON.stringify(body);

export const api = {
  login: (username: string, password: string) =>
    request<{ access_token: string; expires_at: string }>("/auth/login", {
      method: "POST",
      body: json({ username, password }),
    }),
  me: () => request<{ username: string }>("/auth/me"),

  llmStatus: () => request<LlmStatus>("/llm/status"),

  listProjects: () => request<ProjectSummary[]>("/projects"),
  getProject: (id: string) => request<Project>(`/projects/${id}`),
  createProject: (name: string, description: string) =>
    request<Project>("/projects", { method: "POST", body: json({ name, description }) }),
  updateProject: (id: string, patch: { name?: string; description?: string }) =>
    request<Project>(`/projects/${id}`, { method: "PATCH", body: json(patch) }),
  deleteProject: (id: string) => request<void>(`/projects/${id}`, { method: "DELETE" }),

  listFiles: (projectId: string) => request<ProjectFile[]>(`/projects/${projectId}/files`),
  setFileKind: (fileId: string, kind: FileKind) =>
    request<ProjectFile>(`/files/${fileId}`, { method: "PATCH", body: json({ kind }) }),
  deleteFile: (fileId: string) => request<void>(`/files/${fileId}`, { method: "DELETE" }),

  jobTypes: () => request<JobType[]>("/job-types"),
  listJobs: (projectId: string) => request<Job[]>(`/projects/${projectId}/jobs`),
  createJob: (projectId: string, type: string) =>
    request<Job>(`/projects/${projectId}/jobs`, { method: "POST", body: json({ type }) }),
  cancelJob: (jobId: string) => request<Job>(`/jobs/${jobId}/cancel`, { method: "POST" }),

  profileVersions: (projectId: string) =>
    request<ProfileVersionSummary[]>(`/projects/${projectId}/profile/versions`),
  profileVersion: (projectId: string, version: number) =>
    request<ProfileVersion>(`/projects/${projectId}/profile/versions/${version}`),
};

/** Download the Hardware_Profile.json of a version. */
export async function downloadProfile(projectId: string, version: number) {
  const resp = await fetch(`/api/projects/${projectId}/profile/versions/${version}/download`, {
    headers: { Authorization: `Bearer ${tokenStore.get() ?? ""}` },
  });
  if (!resp.ok) throw await errorFrom(resp);
  const name =
    /filename="([^"]+)"/.exec(resp.headers.get("Content-Disposition") ?? "")?.[1] ??
    `Hardware_Profile_v${version}.json`;
  saveBlob(await resp.blob(), name);
}

function saveBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

/** Upload with progress (fetch has no upload progress events). */
export function uploadFiles(
  projectId: string,
  files: File[],
  onProgress: (fraction: number) => void,
): Promise<UploadResult> {
  return new Promise((resolve, reject) => {
    const form = new FormData();
    for (const f of files) form.append("files", f, f.name);

    const xhr = new XMLHttpRequest();
    xhr.open("POST", `/api/projects/${projectId}/files`);
    const token = tokenStore.get();
    if (token) xhr.setRequestHeader("Authorization", `Bearer ${token}`);
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total);
    xhr.onload = () => {
      if (xhr.status === 401) onUnauthorized();
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve(JSON.parse(xhr.responseText) as UploadResult);
      } else {
        let msg = `Upload failed (${xhr.status})`;
        try {
          msg = JSON.parse(xhr.responseText).detail ?? msg;
        } catch {
          /* ignore */
        }
        reject(new ApiError(xhr.status, msg));
      }
    };
    xhr.onerror = () => reject(new ApiError(0, "Network error during upload"));
    xhr.send(form);
  });
}

/** Download a file through the authenticated API and hand it to the browser. */
export async function downloadFile(file: ProjectFile) {
  const resp = await fetch(`/api/files/${file.id}/content`, {
    headers: { Authorization: `Bearer ${tokenStore.get() ?? ""}` },
  });
  if (!resp.ok) throw await errorFrom(resp);
  saveBlob(await resp.blob(), file.original_name);
}

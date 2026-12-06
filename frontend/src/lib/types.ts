export type FileKind =
  | "bom"
  | "pin_mapping"
  | "spec_sheet"
  | "datasheet"
  | "schematic"
  | "firmware_config"
  | "readme"
  | "existing_doc"
  | "product_image"
  | "pcb_image"
  | "other";

export const FILE_KIND_LABELS: Record<FileKind, string> = {
  bom: "BOM",
  pin_mapping: "Pin mapping",
  spec_sheet: "Spec sheet",
  datasheet: "Datasheet",
  schematic: "Schematic",
  firmware_config: "Firmware config",
  readme: "README",
  existing_doc: "Existing doc",
  product_image: "Product image",
  pcb_image: "PCB image",
  other: "Other",
};

export type JobStatus =
  | "queued"
  | "waiting_for_llm"
  | "running"
  | "succeeded"
  | "failed"
  | "cancelled";

export const ACTIVE_JOB_STATUSES: JobStatus[] = ["queued", "waiting_for_llm", "running"];

export interface Project {
  id: string;
  name: string;
  description: string;
  created_at: string;
  updated_at: string;
}

export interface ProjectSummary extends Project {
  file_count: number;
}

export interface ProjectFile {
  id: string;
  project_id: string;
  original_name: string;
  content_type: string | null;
  size_bytes: number;
  sha256: string;
  kind: FileKind;
  created_at: string;
}

export interface UploadResult {
  uploaded: ProjectFile[];
  duplicates: { filename: string; existing_file_id: string }[];
  rejected: { filename: string; reason: string }[];
}

export interface Job {
  id: string;
  project_id: string | null;
  type: string;
  status: JobStatus;
  payload: Record<string, unknown>;
  result: Record<string, unknown> | null;
  error: string | null;
  progress: number;
  message: string;
  requires_llm: boolean;
  attempts: number;
  max_attempts: number;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface JobType {
  type: string;
  description: string;
  requires_llm: boolean;
}

export interface LlmBackendStatus {
  configured: boolean;
  available: boolean;
  model: string;
}

export interface LlmStatus {
  text: LlmBackendStatus;
  vision: LlmBackendStatus;
}

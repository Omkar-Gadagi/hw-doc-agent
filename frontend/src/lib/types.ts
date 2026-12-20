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
  | "gerber"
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
  gerber: "Gerber / drill files",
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

// ---- Hardware profile (mirrors backend app/profile/schema.py) ----

export interface Provenance {
  coordinates?: Record<string, string | number | number[]>;
  section?: string | null;
  requirement_id?: string | null;
  source_revision?: string | null;
  file_id: string;
  file_name: string;
  file_kind: string;
  locator: string;
  raw_text: string;
  method: "deterministic" | "text_pattern" | "ocr" | "llm" | "vision" | "manual";
  confidence: number;
}

export interface Measure {
  min: number | null;
  typ: number | null;
  max: number | null;
  unit: string | null;
}

export type FieldValue = Measure | string | number | boolean;

export interface MeasurementCondition {
  current_type: string | null;
  operating_mode: string | null;
  duration: string | null;
  test_condition: string | null;
  bound: string | null;
  raw: string;
}

export interface Observation {
  measurement_condition?: MeasurementCondition | null;
  value: FieldValue;
  display: string;
  source: Provenance;
}

export type FieldStatus = "extracted" | "conflict" | "missing" | "ai_suggested" | "approved" | "edited";

export interface ProfileField {
  measurement_condition?: MeasurementCondition | null;
  key: string;
  label: string;
  category: string;
  value: FieldValue | null;
  display: string | null;
  status: FieldStatus;
  required: boolean;
  observations: Observation[];
  note: string | null;
  conditions?: string | null;
}

export interface Pin {
  connector: string;
  pin: string;
  signal: string;
  direction: string;
  voltage: Measure | null;
  function: string | null;
  notes: string | null;
  source: Provenance;
}

export interface BomLine {
  refs: string[];
  quantity: number;
  value: string | null;
  mpn: string | null;
  manufacturer: string | null;
  footprint: string | null;
  description: string | null;
  dnp: boolean;
  source: Provenance;
}

export interface Interface {
  type: string;
  connector: string | null;
  signals: string[];
  source: Provenance;
}

export interface SourceFile {
  classification_origin?: string;
  classification_reason?: string | null;
  pages?: { page: number; kind: string; status: string; reason: string | null }[];
  file_id: string;
  name: string;
  kind: string;
  sha256: string;
  status: "parsed" | "pending_ai" | "ai_read" | "skipped" | "failed";
  role: string | null;
  message: string | null;
}

export interface ExtractionWarning {
  code: string;
  message: string;
  file_name: string | null;
  locator: string | null;
  fields?: string[];
  id?: string; // schema 1.2+: stable id for answering a check
  resolution?: "ok" | "ask" | null;
  resolved_by?: string | null;
}

export interface LeftOut {
  key: string;
  label: string;
  reason: "removed" | "ask" | "rejected";
  was: string | null;
  note: string | null;
}

export interface Question {
  number: number;
  text: string;
  values: { label: string; value: string | null; source: string | null }[];
}

export interface QuestionsOut {
  project: string;
  version: number;
  status: string;
  questions: Question[];
}

export interface ProfileStats {
  fields_total: number;
  fields_extracted: number;
  fields_conflict: number;
  fields_missing: number;
  fields_approved: number;
  fields_edited: number;
  open_items: number;
  bom_lines: number;
  bom_parts: number;
  pins: number;
  interfaces: number;
  files_parsed: number;
  files_pending_ai: number;
  files_ai_read?: number;
  fields_ai_suggested?: number;
  image_mismatches?: number;
  warnings: number;
}

export interface KeptTable {
  kind: string;
  title: string;
  columns: string[];
  rows: string[][];
  source: Provenance;
}

export interface HardwareProfile {
  schema_version: string;
  generated_at: string;
  fields: Record<string, ProfileField>;
  bom: BomLine[];
  pins: Pin[];
  interfaces: Interface[];
  files: SourceFile[];
  images?: ImageFindings[]; // schema 1.1+
  tables?: KeptTable[]; // schema 1.3+: printed as written (wiring lists)
  warnings: ExtractionWarning[];
  left_out?: LeftOut[]; // schema 1.2+
  stats: ProfileStats;
}

export type ImageCheck = "match" | "mismatch" | "only_image" | "info";

export interface ImageItem {
  kind: "connector" | "marking" | "component" | "led" | "button" | "switch" | "other";
  label: string;
  text: string | null;
  bbox: [number, number, number, number] | null; // fractions of width / height
  check: ImageCheck;
  note: string | null;
}

export interface ImageFindings {
  file_id: string;
  file_name: string;
  kind: string;
  model: string;
  width: number;
  height: number;
  items: ImageItem[];
  summary: string | null;
}

export interface ImageAnalysis {
  file_id: string;
  file_name: string;
  status: "ok" | "failed";
  current: boolean;
  type: "image" | "pages" | null;
  model: string;
  error: string | null;
  seconds: number;
  created_at: string;
}

export type ProfileVersionStatus = "draft" | "approved" | "superseded";

export interface ProfileVersionSummary {
  id: string;
  version: number;
  status: ProfileVersionStatus;
  stats: ProfileStats;
  created_at: string;
  approved_at: string | null;
  approved_by: string | null;
  approval_note: string | null;
}

export type DecisionAction =
  | "accept"
  | "choose"
  | "edit"
  | "not_applicable"
  | "reject"
  | "remove"
  | "ask"
  | "ok";

export interface ObservationRef {
  file_id: string | null;
  locator: string;
  display: string;
}

export interface Decision {
  field_key: string;
  action: DecisionAction;
  choice: ObservationRef | null;
  input: string | null;
  note: string | null;
  decided_by: string;
  decided_at: string | null;
  carried_from: number | null;
}

export interface DecisionIn {
  action: DecisionAction;
  choice?: ObservationRef;
  input?: string;
  note?: string;
}

export interface ProfileVersion extends ProfileVersionSummary {
  profile: HardwareProfile;
  decisions: Decision[];
  open_items: string[];
  can_approve: boolean;
  approve_blocker: string | null;
}

export type ChangeKind = "added" | "removed" | "changed";

export interface FieldChange {
  key: string;
  label: string;
  category: string;
  kind: ChangeKind;
  before: string | null;
  after: string | null;
}

export interface PinChange {
  connector: string;
  pin: string;
  kind: ChangeKind;
  before: string | null;
  after: string | null;
}

export interface BomChange {
  refs: string[];
  kind: ChangeKind;
  before: string | null;
  after: string | null;
}

export interface InterfaceChange {
  type: string;
  connector: string | null;
  kind: ChangeKind;
  before: string | null;
  after: string | null;
}

export interface ProfileDiff {
  fields: FieldChange[];
  pins: PinChange[];
  bom: BomChange[];
  interfaces: InterfaceChange[];
}

export interface DiffOut {
  from_version: number;
  to_version: number;
  diff: ProfileDiff;
  changes: number;
}

export interface ChangeLogEntry {
  version: number;
  approved_at: string | null;
  approved_by: string | null;
  note: string | null;
  unreleased: boolean;
  initial: boolean;
  previous_version: number | null;
  summary: string;
  diff: ProfileDiff;
}

export interface ChangeLog {
  product: string;
  entries: ChangeLogEntry[];
  markdown: string;
}

export interface CategoryOrder {
  category: string;
  label: string;
  order: string[];
  default: string[];
  customized: boolean;
}

export interface Precedence {
  kinds: { kind: string; label: string }[];
  categories: CategoryOrder[];
}

export interface DocumentKind {
  kind: string;
  title: string;
  audience: string;
  sections: { id: string; title: string; kind: "prose" | "table" | "figure" }[];
}

export interface DocumentSummary {
  id: string;
  project_id: string;
  kind: string;
  version: number;
  title: string;
  status: "ready" | "needs_attention";
  profile_version: number;
  model: string | null;
  errors: number;
  warnings: number;
  seconds: number;
  created_at: string;
  review_status: "draft" | "approved" | "superseded";
  approved_at: string | null;
  approved_by: string | null;
}

export interface SectionIssue {
  level: "error" | "warning";
  code: string;
  message: string;
}

export interface DocSection {
  id: string;
  title: string;
  kind: "prose" | "table" | "figure";
  status: "ok" | "warning" | "error";
  markdown: string;
  omitted: boolean;
  original_markdown: string | null;
  revisions: number;
  draft: string | null;
  used_keys: string[];
  issues: SectionIssue[];
  attempts: number;
  sources: string[];
  prompt_tokens: number;
  completion_tokens: number;
}

export interface DocRevision {
  section_id: string | null;
  action: "edit" | "regenerate" | "omit" | "include" | "approve";
  before_markdown: string | null;
  after_markdown: string | null;
  note: string | null;
  by: string;
  created_at: string;
}

export interface ReviewStats {
  prose_sections: number;
  changed_sections: number;
  omitted_sections: number;
  edit_distance_pct: number;
  edits: number;
  regenerations: number;
}

export interface DocumentOut extends DocumentSummary {
  markdown: string;
  sections: DocSection[];
  prompt_version: string;
  approval_note: string | null;
  review_stats: ReviewStats | null;
  updated_at: string | null;
  open_items: string[];
  latest_approved_profile: number | null;
  revisions: DocRevision[];
}

export type ExportFormat = "md" | "html" | "pdf" | "docx";

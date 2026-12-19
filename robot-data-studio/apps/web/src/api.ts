export interface DatasetMetadata {
  path: string;
  format: string;
  version: string;
  robot_type: string;
  total_episodes: number;
  total_frames: number;
  fps: number;
  video_keys: string[];
  scalar_keys: string[];
  features: Record<string, unknown>;
}

export interface Project {
  id: string;
  dataset: DatasetMetadata;
  filter_config?: FilterConfig | null;
}

export interface FormatInfo {
  id: string;
  label: string;
  profile: string;
  can_import: boolean;
  can_export: boolean;
  requires_extra?: boolean;
}

export interface Episode {
  episode_index: number;
  length: number;
  duration_seconds: number;
  tasks: string[];
  subtasks?: EpisodeSubtask[];
  data_file: string;
  video_files: Record<string, string>;
  video_start_seconds: Record<string, number>;
  video_end_seconds: Record<string, number>;
}

export interface EpisodeSubtask {
  start_frame: number;
  end_frame: number;
  start_seconds: number;
  end_seconds: number;
  prompt: string;
  skill: string | null;
  track: string | null;
  is_mistake: boolean;
}

export type CleaningStatus = "passed" | "review" | "excluded" | "unscored";

export interface QualityFinding {
  code: string;
  severity: "info" | "warn" | "error" | "critical";
  message: string;
}

export type ReviewStage = "pending" | "verified" | "approved" | "rejected";
export type ReviewAction = "verify" | "approve" | "reject";

export interface Actor {
  uuid: string | null;
  name: string | null;
  email: string | null;
  role: string | null;
  anonymous: boolean;
}

export interface StageDecision {
  action: ReviewAction;
  actor: Actor;
  at: string;
  note: string | null;
}

/** 两段式留痕。manual 是老接口的直接裁决 —— 它没有经过核验, 界面上要说清这一点。 */
export interface EpisodeReview {
  verification: StageDecision | null;
  approval: StageDecision | null;
  manual: StageDecision | null;
  stage: ReviewStage;
  rejected_at: "verification" | "approval" | "manual" | null;
}

export interface EpisodeQualityResult {
  episode_index: number;
  score: number | null;
  data_quality_score: number | null;
  task_success_score: number | null;
  status: CleaningStatus;
  source: "auto" | "manual";
  per_attribute_scores: Record<string, number>;
  findings: QualityFinding[];
  review_note: string | null;
  review: EpisodeReview | null;
  updated_at: string;
}

export interface CleaningSummary {
  total: number;
  passed_count: number;
  review_count: number;
  excluded_count: number;
  unscored_count: number;
  results: EpisodeQualityResult[];
  config: {
    pass_threshold: number;
    review_threshold: number;
    overwrite_manual: boolean;
    enabled_filter_stages: FilterStageId[];
    quality_weights: Record<string, number>;
  };
  scorer_version: string;
  requires_rerun: boolean;
  previous_scorer_version: string | null;
}

export interface CleaningRun {
  run_id: string;
  status: "queued" | "running" | "succeeded" | "failed";
  summary: CleaningSummary;
}

export type TrainImpact = "A" | "B" | "C" | "D";
export type Fixability = "auto" | "manual" | "external";

export interface BenefitRow {
  code: string;
  train_impact: TrainImpact;
  fixability: Fixability;
  repair_cost: number;
  severity: QualityFinding["severity"];
  affected_episodes: number;
  prevalence: number;
  priority: number;
  known: boolean;
  note: string;
  sample_messages: string[];
}

export interface BenefitReport {
  total_episodes: number;
  scored_episodes: number;
  rows: BenefitRow[];
  unknown_codes: string[];
}

export interface ExportResult {
  output_path: string;
  report_path: string;
  format: string;
  episode_count: number;
}

export interface ReportSignalPoint {
  timestamp: number;
  value: number;
}

export interface ReportGripperSeries {
  label: string;
  dimension_index: number;
  points: ReportSignalPoint[];
}

export interface ReportSignals {
  episode_index: number;
  gripper_series: ReportGripperSeries[];
  episode_durations: {
    episode_index: number;
    duration_seconds: number;
  }[];
  mean_episode_duration_seconds: number;
  gripper_unavailable_reason: string | null;
}

export interface VlmSettings {
  enabled: boolean;
  provider: string;
  model: string;
  api_base_url: string | null;
  api_key?: string | null;
  api_key_configured?: boolean;
  prompt: string;
  sample_frames: number;
}

export type FilterStageId =
  | "visual_quality"
  | "sudden_change"
  | "state_action_alignment"
  | "extreme_value"
  | "kinematic_consistency"
  | "orientation_alignment"
  | "metadata_completeness"
  | "multimodal_alignment";

export type FilterStatus = "passed" | "review" | "skipped";

export interface FilterFinding {
  code: string;
  severity: "info" | "warn" | "error" | "critical";
  message: string;
}

export interface VisualQualityMetricSample {
  frame: number;
  timestamp: number;
  sharpness: number | null;
  brightness: number | null;
  contrast: number | null;
}

export interface VisualQualityIncident {
  id: string;
  camera: string;
  issue: string;
  start_frame: number;
  end_frame: number;
  start_timestamp: number;
  end_timestamp: number;
  sample_count: number;
  worst_value: number | string;
  threshold: number | string;
  representative_frames: {
    frame: number;
    timestamp: number;
  }[];
}

export interface VisualQualityDetail {
  sampled_frame_count: number;
  camera_count: number;
  issue_sample_count: number;
  affected_camera_count: number;
  episode_frame_count: number;
  episode_duration_seconds: number;
  incidents: VisualQualityIncident[];
  metrics: Record<string, VisualQualityMetricSample[]>;
}

export interface FilterDetail {
  stage_id: FilterStageId;
  episode_index: number;
  title: string;
  status: FilterStatus;
  series: Record<string, number[]>;
  thresholds: Record<string, Record<string, number>>;
  table_rows: Record<string, unknown>[];
  parameters: Record<string, unknown>;
  findings: FilterFinding[];
  skipped_reason: string | null;
  limitation_reason?: string | null;
  limitations?: string[];
  visual_quality?: VisualQualityDetail | null;
}

export interface FilterSummary {
  dataset_path: string;
  total_episodes: number;
  total_frames: number;
  stages: {
    id: FilterStageId;
    label: string;
    count: number;
    status: FilterStatus;
    skipped_reason: string | null;
    limitation_reason?: string | null;
  }[];
  episodes: {
    episode_index: number;
    stage_status: Record<
      FilterStageId,
      {
        count: number;
        status: FilterStatus;
        score: number | null;
        severity: "none" | "warning" | "critical";
        skipped_reason: string | null;
        limitation_reason?: string | null;
        semantics_version?: string | null;
      }
    >;
    critical_findings: FilterFinding[];
  }[];
}

export interface FilterRun {
  run_id: string;
  status: "succeeded" | "failed";
  summary: FilterSummary;
}

export interface FilterConfig {
  gripper_indices: number[];
  enabled_filter_stages?: FilterStageId[];
  visual_quality: {
    sample_fps: number;
    max_frames_per_video: number;
    max_parallel_video_decodes: number;
    sample_width: number;
    sample_height: number;
    blur_laplacian_threshold: number;
    dark_mean_threshold: number;
    bright_mean_threshold: number;
    dark_global_mean_threshold: number;
    dark_global_p75_threshold: number;
    bright_global_mean_threshold: number;
    bright_global_p75_threshold: number;
    low_contrast_std_threshold: number;
    freeze_mse_threshold: number;
    freeze_min_run: number;
  };
  kinematics: {
    urdf_path: string | null;
    end_effector_link: string | null;
    joint_names: string[];
    joint_state_indices: number[];
    eef_position_indices: number[];
    position_tolerance: number;
    resolve_tcp_offset: boolean;
  };
  time_sync: {
    timestamp_jitter_seconds: number;
    timestamp_jitter_ratio: number;
    duration_tolerance_seconds: number;
    video_boundary_tolerance_seconds: number;
  };
  multimodal_alignment?: {
    target_fps: number;
    interpolation: "nearest" | "linear" | "cubic";
    max_gap_fill_ms: number;
    timestamp_jitter_threshold_ms: number;
    enable_cross_modal: boolean;
    enable_vision_tactile: boolean;
    enable_action_vision: boolean;
    enable_audio_text: boolean;
    similarity_threshold: number;
    dtw_radius: number;
    device: "cpu" | "cuda";
  };
}

export interface CleaningRuleConfig {
  enabled_filter_stages: FilterStageId[];
  quality_weights: Record<string, number>;
}

export interface ScannedDataset {
  path: string;
  name: string;
  /** unmapped_hdf5 = 认得出是 HDF5 但没有可用的适配器, 正需要一份字段映射。 */
  kind: "dataset" | "unmapped_hdf5";
  format: string | null;
  format_label: string | null;
  size_bytes: number;
  total_episodes: number | null;
  total_frames: number | null;
  fps: number | null;
  duration_seconds: number | null;
  video_keys: string[];
  scalar_keys: string[];
  robot_type: string | null;
  has_fieldmap: boolean;
  error: string | null;
}

export interface ScanResult {
  root: string;
  scanned_at: string;
  total_size_bytes: number;
  dataset_count: number;
  unmapped_count: number;
  truncated: boolean;
  datasets: ScannedDataset[];
}

export interface HDF5Node {
  path: string;
  kind: "group" | "dataset";
  shape: number[] | null;
  dtype: string | null;
  attrs: Record<string, string>;
}

export interface HDF5FieldMapping {
  version: number;
  /** 一文件一集时用, 多个模式逗号分隔 */
  episode_glob: string;
  /** 一文件多集时用, 如 data/demo_* */
  episode_group: string | null;
  action_dataset: string;
  state_dataset: string | null;
  timestamp_dataset: string | null;
  image_dataset: string | null;
  fps: number;
  robot_type: string;
}

export interface HDF5Structure {
  path: string;
  inspected_file: string | null;
  file_count: number;
  truncated: boolean;
  nodes: HDF5Node[];
  suggestions: Record<string, string | null>;
  suggested_fieldmap: HDF5FieldMapping;
  fieldmap_path: string;
  existing_fieldmap: HDF5FieldMapping | null;
}

function normalizeFilesystemPath(path: string) {
  return path.trim().replace(/^(['"])(.*)\1$/, "$2").trim();
}

/** 生产环境子应用挂在 /rds/ 下，API 要带同样前缀；dev 下 BASE_URL 为 "/" ⇒ 空前缀 */
export const API_BASE = import.meta.env.BASE_URL.replace(/\/$/, "");

export function apiUrl(path: string): string {
  return `${API_BASE}${path}`;
}

let refreshInFlight: Promise<boolean> | null = null;

/**
 * 子应用的 fetch 不会自动续期:主站的 axios 拦截器只在父页面自己发请求时才刷新,
 * 所以我们停在 iframe 里操作时,authtoken 一过期子应用就全线 401。
 * 这里主动向主站换一次新 token。并发的 401 共用同一个请求,避免打出一串 refresh-token。
 */
function refreshSession(): Promise<boolean> {
  if (!refreshInFlight) {
    refreshInFlight = fetch("/auth/refresh-token", { method: "POST" })
      .then((response) => response.ok)
      .catch(() => false)
      .finally(() => {
        refreshInFlight = null;
      });
  }
  return refreshInFlight;
}

/**
 * 401 时续期一次并重试。"/auth/refresh-token" 是刻意用根绝对路径 ——
 * 它就该命中主站 NestJS(不是 RDS 后端),这也正是本函数存在的理由。
 * 其余所有后端调用仍必须走 apiUrl()。
 */
export async function fetchWithAuth(input: string, init?: RequestInit): Promise<Response> {
  const response = await fetch(input, init);
  if (response.status !== 401 || !(await refreshSession())) {
    return response;
  }
  return fetch(input, init);
}

async function request<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await fetchWithAuth(apiUrl(url), {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({ detail: response.statusText }));
    throw new Error(body.detail ?? "Request failed");
  }
  return response.json();
}

export function listFormats() {
  return request<FormatInfo[]>("/api/formats");
}

export function listDatasetPaths() {
  return request<string[]>("/api/dataset-paths");
}

export interface DatasetUploadResult {
  path: string;
  filename: string;
  extracted: boolean;
  format_hint: string | null;
}

export async function uploadDataset(
  file: File,
  onProgress?: (pct: number) => void,
): Promise<DatasetUploadResult> {
  return new Promise((resolve, reject) => {
    const formData = new FormData();
    formData.append("file", file);
    const xhr = new XMLHttpRequest();
    xhr.open("POST", apiUrl("/api/datasets/upload"));
    xhr.upload.addEventListener("progress", (event) => {
      if (event.lengthComputable && onProgress) {
        onProgress(Math.round((event.loaded / event.total) * 100));
      }
    });
    xhr.addEventListener("load", () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve(JSON.parse(xhr.responseText));
      } else {
        try {
          const body = JSON.parse(xhr.responseText);
          reject(new Error(body.detail ?? "上传失败"));
        } catch {
          reject(new Error(`上传失败 (${xhr.status})`));
        }
      }
    });
    xhr.addEventListener("error", () => { reject(new Error("网络错误，上传失败")); });
    xhr.send(formData);
  });
}

export interface FolderUploadResult {
  path: string;
  filename: string;
  folder: boolean;
  files_saved: number;
  errors: string[] | null;
}

export async function uploadFolder(
  files: File[],
  folderName: string,
  onProgress?: (pct: number) => void,
): Promise<FolderUploadResult> {
  return new Promise((resolve, reject) => {
    const formData = new FormData();
    for (const file of files) {
      // webkitRelativePath 形如 "topFolder/subdir/file.txt"
      const relPath = file.webkitRelativePath || `${folderName}/${file.name}`;
      formData.append("files", file, relPath);
    }
    const xhr = new XMLHttpRequest();
    xhr.open("POST", apiUrl("/api/datasets/upload-folder"));
    xhr.upload.addEventListener("progress", (event) => {
      if (event.lengthComputable && onProgress) {
        onProgress(Math.round((event.loaded / event.total) * 100));
      }
    });
    xhr.addEventListener("load", () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve(JSON.parse(xhr.responseText));
      } else {
        try {
          const body = JSON.parse(xhr.responseText);
          reject(new Error(body.detail ?? "上传失败"));
        } catch {
          reject(new Error(`上传失败 (${xhr.status})`));
        }
      }
    });
    xhr.addEventListener("error", () => { reject(new Error("网络错误，上传失败")); });
    xhr.send(formData);
  });
}

export function importDataset(path: string, formatHint?: string, projectUuid?: string) {
  const normalizedPath = normalizeFilesystemPath(path);
  const body = formatHint && formatHint !== "auto" ? { path: normalizedPath, format_hint: formatHint } : { path: normalizedPath };
  const queryParameters = projectUuid ? `?project_uuid=${encodeURIComponent(projectUuid)}` : "";
  return request<Project>(`/api/projects${queryParameters}`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function listEpisodes(projectId: string) {
  return request<Episode[]>(`/api/projects/${projectId}/episodes?limit=500`);
}

export function getReportSignals(projectId: string, episodeIndex: number) {
  return request<ReportSignals>(
    `/api/projects/${projectId}/report-signals?episode_index=${episodeIndex}`,
  );
}

export function createRecording(projectId: string, episodeIndex: number) {
  return request<{ recording_url: string }>(
    `/api/projects/${projectId}/episodes/${episodeIndex}/recording`,
    { method: "POST" },
  );
}

export function warmRecording(projectId: string, episodeIndex: number) {
  return request<{ status: "warmed" }>(
    `/api/projects/${projectId}/episodes/${episodeIndex}/recording/warm`,
    { method: "POST" },
  );
}

export function createMontage(projectId: string, episodeIndex: number) {
  return request<{ montage_url: string }>(
    `/api/projects/${projectId}/episodes/${episodeIndex}/montage`,
    { method: "POST" },
  );
}

export function exportDataset(projectId: string, episodeIndexes: number[], format: string, outputDir = "") {
  const normalizedOutputDir = normalizeFilesystemPath(outputDir);
  return request<ExportResult>(`/api/projects/${projectId}/exports`, {
    method: "POST",
    body: JSON.stringify({
      episode_indexes: episodeIndexes,
      format,
      options: normalizedOutputDir ? { output_dir: normalizedOutputDir } : {},
    }),
  });
}

export interface MissionOption { uuid: string; name: string }

/** 归档的结局。skipped = 结果没变过, 不必重传。 */
export type ArchiveItemStatus = "archived" | "failed" | "skipped";

export interface ArchiveItem {
  episode_index: number;
  status: ArchiveItemStatus;
  filename: string;
  file_uuid: string | null;
  error: string | null;
}

/** 落盘的那一份。字段比 ArchiveItem 多, 因为它是「上次传的到底是哪个文件」的凭据。 */
export interface ArchiveEntry {
  episode_index: number;
  status: "archived" | "failed";
  filename: string;
  mission_uuid: string | null;
  file_uuid: string | null;
  md5: string | null;
  source_updated_at: string | null;
  archived_at: string | null;
  error: string | null;
}

export interface ArchiveState {
  mission_uuid: string | null;
  dataset_name: string;
  items: ArchiveEntry[];
  summary: { archived: number; failed: number; passed: number };
}

export function listProjectMissions(projectId: string, projectUuid?: string | null) {
  const query = projectUuid ? `?project_uuid=${encodeURIComponent(projectUuid)}` : "";
  return request<{ project_uuid: string | null; missions: MissionOption[] }>(
    `/api/projects/${projectId}/missions${query}`,
  );
}

export function getArchiveState(projectId: string) {
  return request<ArchiveState>(`/api/projects/${projectId}/archive`);
}

export function setArchiveMission(projectId: string, missionUuid: string) {
  return request<{ mission_uuid: string; dataset_name: string }>(
    `/api/projects/${projectId}/archive/config`,
    { method: "PUT", body: JSON.stringify({ mission_uuid: missionUuid }) },
  );
}

export function archiveEpisodes(
  projectId: string,
  episodeIndexes: number[],
  missionUuid: string,
  options: { projectUuid?: string | null; force?: boolean } = {},
) {
  return request<{ mission_uuid: string; results: ArchiveItem[] }>(
    `/api/projects/${projectId}/archive`,
    {
      method: "POST",
      body: JSON.stringify({
        episode_indexes: episodeIndexes,
        mission_uuid: missionUuid,
        ...(options.projectUuid ? { project_uuid: options.projectUuid } : {}),
        ...(options.force ? { force: true } : {}),
      }),
    },
  );
}

export function runCleaning(
  projectId: string,
  vlm?: VlmSettings,
  episodeIndexes?: number[],
  ruleConfig?: CleaningRuleConfig,
) {
  return request<CleaningRun>(`/api/projects/${projectId}/cleaning/runs`, {
    method: "POST",
    body: JSON.stringify({
      pass_threshold: 0.8,
      review_threshold: 0.6,
      ...ruleConfig,
      ...(vlm ? { vlm: writableVlmSettings(vlm) } : {}),
      ...(episodeIndexes ? { episode_indexes: episodeIndexes } : {}),
    }),
  });
}

export function fetchBenefitReport(projectId: string) {
  return request<BenefitReport>(`/api/projects/${projectId}/benefit`);
}

export function saveVlmSettings(projectId: string, settings: VlmSettings) {
  return request<VlmSettings>(`/api/projects/${projectId}/vlm-settings`, {
    method: "PATCH",
    body: JSON.stringify(writableVlmSettings(settings)),
  });
}

export function getVlmSettings(projectId: string) {
  return request<VlmSettings>(`/api/projects/${projectId}/vlm-settings`);
}

function writableVlmSettings(settings: VlmSettings) {
  const { api_key_configured: _apiKeyConfigured, ...writable } = settings;
  return writable;
}

export function updateEpisodeDecision(
  projectId: string,
  episodeIndex: number,
  decision:
    | { action: ReviewAction; note?: string }
    | { status: Exclude<CleaningStatus, "unscored">; note?: string },
) {
  return request<EpisodeQualityResult>(
    `/api/projects/${projectId}/episodes/${episodeIndex}/decision`,
    {
      method: "PATCH",
      body: JSON.stringify(decision),
    },
  );
}

export function runFilters(projectId: string) {
  return request<FilterRun>(`/api/projects/${projectId}/filters/runs`, { method: "POST" });
}

export interface PipelineProgress {
  phase: "cleaning" | "filters";
  completed: number;
  total: number;
}

export interface PipelineRunResult {
  cleaning: CleaningRun;
  filters: FilterRun;
}

export async function runPipelineStream(
  projectId: string,
  vlm: VlmSettings | undefined,
  episodeIndexes: number[] | undefined,
  ruleConfig: CleaningRuleConfig | undefined,
  onProgress: (progress: PipelineProgress) => void,
): Promise<PipelineRunResult> {
  const response = await fetchWithAuth(apiUrl(`/api/projects/${projectId}/pipeline/runs/stream`), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      pass_threshold: 0.8,
      review_threshold: 0.6,
      ...ruleConfig,
      ...(vlm ? { vlm: writableVlmSettings(vlm) } : {}),
      ...(episodeIndexes ? { episode_indexes: episodeIndexes } : {}),
    }),
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({ detail: response.statusText }));
    throw new Error(body.detail ?? "Pipeline stream failed");
  }
  if (!response.body) {
    return (await response.json()) as PipelineRunResult;
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let result: PipelineRunResult | null = null;
  let errorMessage: string | null = null;

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let frameEnd = buffer.indexOf("\n\n");
    while (frameEnd !== -1) {
      const frame = buffer.slice(0, frameEnd);
      buffer = buffer.slice(frameEnd + 2);
      const event = parseSseFrame(frame);
      if (event) {
        switch (event.name) {
        case "progress": {
          onProgress({
            phase: event.data.phase as "cleaning" | "filters",
            completed: Number(event.data.completed),
            total: Number(event.data.total),
          });

        break;
        }
        case "done": {
          result = {
            cleaning: event.data.cleaning as CleaningRun,
            filters: event.data.filters as FilterRun,
          };

        break;
        }
        case "error": {
          errorMessage = String(event.data.message ?? "Pipeline failed");

        break;
        }
        // No default
        }
      }
      frameEnd = buffer.indexOf("\n\n");
    }
  }

  if (errorMessage) throw new Error(errorMessage);
  if (!result) throw new Error("Pipeline stream ended without result");
  return result;
}

function parseSseFrame(frame: string): { name: string; data: Record<string, unknown> } | null {
  let name = "message";
  let dataLine = "";
  for (const line of frame.split("\n")) {
    if (line.startsWith("event:")) {
      name = line.slice(6).trim();
    } else if (line.startsWith("data:")) {
      dataLine += line.slice(5).trim();
    }
  }
  if (!dataLine) return null;
  try {
    return { name, data: JSON.parse(dataLine) as Record<string, unknown> };
  } catch {
    return null;
  }
}

export function getFilterDetail(projectId: string, stageId: FilterStageId, episodeIndex: number) {
  return request<FilterDetail>(`/api/projects/${projectId}/filters/${stageId}/episodes/${episodeIndex}`);
}

export function saveFilterConfig(projectId: string, config: Partial<FilterConfig>) {
  return request<FilterConfig>(`/api/projects/${projectId}/filters/config`, {
    method: "PATCH",
    body: JSON.stringify(config),
  });
}

export async function uploadKinematicsUrdf(projectId: string, file: File) {
  const response = await fetchWithAuth(
    apiUrl(`/api/projects/${projectId}/filters/kinematics/urdf?filename=${encodeURIComponent(file.name)}`),
    {
      method: "POST",
      headers: { "Content-Type": "application/octet-stream" },
      body: await file.arrayBuffer(),
    },
  );
  if (!response.ok) {
    const body = await response.json().catch(() => ({ detail: response.statusText }));
    throw new Error(body.detail ?? "Request failed");
  }
  return response.json() as Promise<{ filename: string; path: string }>;
}

export function scanDatasets(path: string, limit = 500) {
  return request<ScanResult>("/api/datasets/scan", {
    method: "POST",
    body: JSON.stringify({ path: normalizeFilesystemPath(path), limit }),
  });
}

export function inspectDataset(path: string) {
  return request<HDF5Structure>(
    `/api/datasets/inspect?path=${encodeURIComponent(normalizeFilesystemPath(path))}`,
  );
}

export function readFieldMap(path: string) {
  return request<HDF5FieldMapping>(
    `/api/datasets/fieldmap?path=${encodeURIComponent(normalizeFilesystemPath(path))}`,
  );
}

export function saveFieldMap(path: string, mapping: HDF5FieldMapping) {
  return request<{ fieldmap_path: string; episode_count: number }>("/api/datasets/fieldmap", {
    method: "PUT",
    body: JSON.stringify({ path: normalizeFilesystemPath(path), mapping }),
  });
}

export interface FsEntry {
  name: string;
  path: string;
  kind: "dir" | "hdf5";
  size_bytes: number;
  has_fieldmap: boolean;
}

export interface FsListing {
  path: string;
  parent: string | null;
  entries: FsEntry[];
  truncated: boolean;
}

/** 传空路径时后端从 samples 目录开始列。 */
export function listDirectory(path: string) {
  const cleaned = normalizeFilesystemPath(path);
  const query = cleaned ? `?path=${encodeURIComponent(cleaned)}` : "";
  return request<FsListing>(`/api/fs/list${query}`);
}

// ── 训练 ──────────────────────────────────────────────────────────────
//
// 训练跨整个语料, 所以走顶层的 /api/training/*, 不挂在某个 project 下面。

export type TrainingState =
  | "pending"
  | "launching"
  | "running"
  | "succeeded"
  | "failed"
  | "stopped"
  | "lost";

export interface GpuInfo {
  index: number;
  uuid: string;
  name: string;
  memory_total_mb: number;
  memory_used_mb: number;
  memory_free_mb: number;
  utilization: number | null;
  processes: string[];
  reserved_by: string | null;
  eligible: boolean;
  reason: string | null;
}

export interface TrainingConfigInfo {
  config_id: string;
  path: string;
}

export interface TrainingCheckpoint {
  step: number;
  path: string;
  has_hf_ckpt: boolean;
  created_at: string | null;
}

export interface TrainingSpec {
  config_id: string;
  run_name: string;
  gpu_indexes: number[];
  max_steps: number;
  resume_from: string | null;
}

export interface TrainingJob {
  id: string;
  spec: TrainingSpec;
  project_ids: string[];
  state: TrainingState;
  run_dir: string;
  pid: number | null;
  pgid: number | null;
  boot_id: string | null;
  exit_code: number | null;
  log_offset: number;
  last_step: number | null;
  last_loss: number | null;
  checkpoints: TrainingCheckpoint[];
  error: string | null;
  created_at: string;
  updated_at: string;
}

export interface CreateTrainingJobRequest {
  config_id: string;
  run_name: string;
  gpu_count: number;
  max_steps: number;
  project_ids?: string[];
}

export interface TrainingLogChunk {
  text: string;
  offset: number;
}

export function listTrainingGpus() {
  return request<GpuInfo[]>("/api/training/gpus");
}

export function listTrainingConfigs() {
  return request<TrainingConfigInfo[]>("/api/training/configs");
}

export function listTrainingJobs() {
  return request<TrainingJob[]>("/api/training/jobs");
}

export function createTrainingJob(body: CreateTrainingJobRequest) {
  return request<TrainingJob>("/api/training/jobs", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function stopTrainingJob(jobId: string) {
  return request<TrainingJob>(`/api/training/jobs/${jobId}/stop`, { method: "POST" });
}

/** 204 无正文, 所以不能走 request() —— 它一定会去 parse json。 */
export async function deleteTrainingJob(jobId: string): Promise<void> {
  const response = await fetchWithAuth(apiUrl(`/api/training/jobs/${jobId}`), {
    method: "DELETE",
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({ detail: response.statusText }));
    throw new Error(body.detail ?? "Request failed");
  }
}

export function getTrainingLogs(jobId: string, offset = 0) {
  return request<TrainingLogChunk>(`/api/training/jobs/${jobId}/logs?offset=${offset}`);
}

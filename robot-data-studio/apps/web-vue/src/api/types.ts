export type DatasetMetadata = {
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
};

export type Project = {
  id: string;
  dataset: DatasetMetadata;
  filter_config?: FilterConfig | null;
};

export type FormatInfo = {
  id: string;
  label: string;
  profile: string;
  can_import: boolean;
  can_export: boolean;
  requires_extra?: boolean;
};

export type Episode = {
  episode_index: number;
  length: number;
  duration_seconds: number;
  tasks: string[];
  subtasks?: EpisodeSubtask[];
  data_file: string;
  video_files: Record<string, string>;
  video_start_seconds: Record<string, number>;
  video_end_seconds: Record<string, number>;
};

export type EpisodeVideoUrl = {
  url: string;
  camera: string;
  expires_at: number;
  boundary: string;
};

export type EpisodeSubtask = {
  start_frame: number;
  end_frame: number;
  start_seconds: number;
  end_seconds: number;
  prompt: string;
  skill: string | null;
  track: string | null;
  is_mistake: boolean;
};

export type CleaningStatus = "passed" | "review" | "excluded" | "unscored";

export type QualityFinding = {
  code: string;
  severity: "info" | "warn" | "error" | "critical";
  message: string;
};

export type ReviewStage = "pending" | "verified" | "approved" | "rejected";
export type ReviewAction = "verify" | "approve" | "reject";

export type Actor = {
  uuid: string | null;
  name: string | null;
  email: string | null;
  role: string | null;
  anonymous: boolean;
};

export type ReviewProducerSnapshot = {
  source: "audit_event" | "label_timeline";
  kind: string | null;
  name: string | null;
  version: string | null;
  model_name: string | null;
  model_version: string | null;
  prompt_version: string | null;
};

export type ReviewVlmSnapshot = {
  provider: string | null;
  model: string | null;
  model_version: string | null;
  prompt_version: string | null;
};

export type ReviewBasisEvent = {
  event_id: string;
  code: string;
  severity: QualityFinding["severity"];
  summary: string;
  start_seconds: number | null;
  end_seconds: number | null;
  producer: ReviewProducerSnapshot;
};

export type StageDecision = {
  action: ReviewAction;
  actor: Actor;
  at: string;
  note: string | null;
  basis_event_ids?: string[];
  basis_events?: ReviewBasisEvent[];
  producer_snapshots?: ReviewProducerSnapshot[];
  vlm_snapshot?: ReviewVlmSnapshot | null;
  effective_status?: CleaningStatus | null;
  gate_denial_reasons?: string[];
};

export type ReviewSyncResult = {
  status: "synced" | "skipped" | "failed";
  reason?: string | null;
  error?: string | null;
};

/** 两段式留痕。manual 是老接口的直接裁决 —— 它没有经过核验, 界面上要说清这一点。 */
export type EpisodeReview = {
  verification: StageDecision | null;
  approval: StageDecision | null;
  manual: StageDecision | null;
  stage: ReviewStage;
  rejected_at: "verification" | "approval" | "manual" | null;
};

export type CostEntry = {
  episode_index: number;
  image_count: number;
  duration_seconds: number;
  input_tokens: number;
  output_tokens: number;
  input_price_per_million: number;
  output_price_per_million: number;
  cost: number;
  cost_source: "measured" | "estimated" | "unrecorded";
};

export type CostSettings = {
  input_price_per_million: number;
  output_price_per_million: number;
  budget: number | null;
};

export type BudgetPaused = {
  message: string;
  estimated_cost: number;
  budget: number;
};

export type CostTable = {
  project_id: string;
  total_cost: number;
  rows: Array<CostEntry & { cost_source: CostEntry["cost_source"] }>;
};

export type CostTableDownload = {
  format: "json" | "csv";
  url: string;
};

export type ExecutionFactorName = "cleanliness" | "steadiness" | "efficiency";

export type ExecutionFactorValue = {
  value: number | null;
  limitation: string | null;
};

export type ExecutionFactors = Record<ExecutionFactorName, ExecutionFactorValue>;

export type EpisodeQualityResult = {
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
  cost: CostEntry | null;
  execution_factors?: ExecutionFactors | null;
  updated_at: string;
};

export type EpisodeDecisionResult = EpisodeQualityResult & {
  review_sync: ReviewSyncResult;
};

export type CleaningSummary = {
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
    execution_weights?: Record<ExecutionFactorName, number>;
  };
  scorer_version: string;
  requires_rerun: boolean;
  previous_scorer_version: string | null;
  total_cost: number;
  cost_count: number;
};

export type CleaningRun = {
  run_id: string;
  status: "queued" | "running" | "succeeded" | "failed";
  summary: CleaningSummary;
};

export type TrainImpact = "A" | "B" | "C" | "D";
export type Fixability = "auto" | "manual" | "external";

export type BenefitRow = {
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
};

export type BenefitReport = {
  total_episodes: number;
  scored_episodes: number;
  rows: BenefitRow[];
  unknown_codes: string[];
};

export type ExportResult = {
  output_path: string;
  report_path: string;
  format: string;
  episode_count: number;
};

export type ReportSignalPoint = {
  timestamp: number;
  value: number;
};

export type ReportGripperSeries = {
  label: string;
  dimension_index: number;
  points: ReportSignalPoint[];
};

export type ReportSignals = {
  episode_index: number;
  gripper_series: ReportGripperSeries[];
  episode_durations: Array<{
    episode_index: number;
    duration_seconds: number;
  }>;
  mean_episode_duration_seconds: number;
  gripper_unavailable_reason: string | null;
};

export type VlmSettings = {
  enabled: boolean;
  provider: string;
  model: string;
  api_base_url: string | null;
  api_key?: string | null;
  api_key_configured?: boolean;
  prompt: string;
  sample_frames: number;
};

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

export type FilterFinding = {
  code: string;
  severity: "info" | "warn" | "error" | "critical";
  message: string;
};

export type VisualQualityMetricSample = {
  frame: number;
  timestamp: number;
  sharpness: number | null;
  brightness: number | null;
  contrast: number | null;
};

export type VisualQualityIncident = {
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
  representative_frames: Array<{
    frame: number;
    timestamp: number;
  }>;
};

export type VisualQualityDetail = {
  sampled_frame_count: number;
  camera_count: number;
  issue_sample_count: number;
  affected_camera_count: number;
  episode_frame_count: number;
  episode_duration_seconds: number;
  incidents: VisualQualityIncident[];
  metrics: Record<string, VisualQualityMetricSample[]>;
};

export type FilterDetail = {
  stage_id: FilterStageId;
  episode_index: number;
  title: string;
  status: FilterStatus;
  series: Record<string, number[]>;
  thresholds: Record<string, Record<string, number>>;
  table_rows: Array<Record<string, unknown>>;
  parameters: Record<string, unknown>;
  findings: FilterFinding[];
  skipped_reason: string | null;
  visual_quality?: VisualQualityDetail | null;
};

export type FilterSummary = {
  dataset_path: string;
  total_episodes: number;
  total_frames: number;
  stages: Array<{
    id: FilterStageId;
    label: string;
    count: number;
    status: FilterStatus;
    skipped_reason: string | null;
  }>;
  episodes: Array<{
    episode_index: number;
    stage_status: Record<
      FilterStageId,
      {
        count: number;
        status: FilterStatus;
        score: number | null;
        severity: "none" | "warning" | "critical";
        skipped_reason: string | null;
      }
    >;
    critical_findings: FilterFinding[];
  }>;
};

export type FilterRun = {
  run_id: string;
  status: "succeeded" | "failed";
  summary: FilterSummary;
};

export type FilterConfig = {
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
};

export type CleaningRuleConfig = {
  enabled_filter_stages: FilterStageId[];
  quality_weights: Record<string, number>;
  execution_weights: Record<ExecutionFactorName, number>;
};

export type ScannedDataset = {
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
};

export type ScanResult = {
  root: string;
  scanned_at: string;
  total_size_bytes: number;
  dataset_count: number;
  unmapped_count: number;
  truncated: boolean;
  datasets: ScannedDataset[];
};

export type HDF5Node = {
  path: string;
  kind: "group" | "dataset";
  shape: number[] | null;
  dtype: string | null;
  attrs: Record<string, string>;
};

export type HDF5FieldMapping = {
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
};

export type HDF5Structure = {
  path: string;
  inspected_file: string | null;
  file_count: number;
  truncated: boolean;
  nodes: HDF5Node[];
  suggestions: Record<string, string | null>;
  suggested_fieldmap: HDF5FieldMapping;
  fieldmap_path: string;
  existing_fieldmap: HDF5FieldMapping | null;
};

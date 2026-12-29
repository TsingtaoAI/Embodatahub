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

export interface EpisodeVideoUrl {
    url: string;
    camera: string;
    expires_at: number;
    boundary: string;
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

export type CleaningStatus = 'passed' | 'review' | 'excluded' | 'unscored';

export interface QualityFinding {
    code: string;
    severity: 'info' | 'warn' | 'error' | 'critical';
    message: string;
}

export type ReviewStage = 'pending' | 'verified' | 'approved' | 'rejected';
export type ReviewAction = 'verify' | 'approve' | 'reject';

export interface Actor {
    uuid: string | null;
    name: string | null;
    email: string | null;
    role: string | null;
    anonymous: boolean;
}

export interface ReviewProducerSnapshot {
    source: 'audit_event' | 'label_timeline';
    kind: string | null;
    name: string | null;
    version: string | null;
    model_name: string | null;
    model_version: string | null;
    prompt_version: string | null;
}

export interface ReviewVlmSnapshot {
    provider: string | null;
    model: string | null;
    model_version: string | null;
    prompt_version: string | null;
}

export interface ReviewBasisEvent {
    event_id: string;
    code: string;
    severity: QualityFinding['severity'];
    summary: string;
    start_seconds: number | null;
    end_seconds: number | null;
    producer: ReviewProducerSnapshot;
}

export interface StageDecision {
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
}

export interface ReviewSyncResult {
    status: 'synced' | 'skipped' | 'failed';
    reason?: string | null;
    error?: string | null;
}

/** 两段式留痕。manual 是老接口的直接裁决 —— 它没有经过核验, 界面上要说清这一点。 */
export interface EpisodeReview {
    verification: StageDecision | null;
    approval: StageDecision | null;
    manual: StageDecision | null;
    stage: ReviewStage;
    rejected_at: 'verification' | 'approval' | 'manual' | null;
}

export interface CostEntry {
    episode_index: number;
    image_count: number;
    duration_seconds: number;
    input_tokens: number;
    output_tokens: number;
    input_price_per_million: number;
    output_price_per_million: number;
    cost: number;
    cost_source: 'measured' | 'estimated' | 'unrecorded';
}

export interface CostSettings {
    input_price_per_million: number;
    output_price_per_million: number;
    budget: number | null;
}

export interface BudgetPaused {
    message: string;
    estimated_cost: number;
    budget: number;
}

export interface CostTable {
    project_id: string;
    total_cost: number;
    rows: (CostEntry & { cost_source: CostEntry['cost_source'] })[];
}

export interface CostTableDownload {
    format: 'json' | 'csv';
    url: string;
}

export type ExecutionFactorName = 'cleanliness' | 'steadiness' | 'efficiency';

export interface ExecutionFactorValue {
    value: number | null;
    limitation: string | null;
}

export type ExecutionFactors = Record<
    ExecutionFactorName,
    ExecutionFactorValue
>;

export interface EpisodeQualityResult {
    episode_index: number;
    score: number | null;
    data_quality_score: number | null;
    task_success_score: number | null;
    status: CleaningStatus;
    source: 'auto' | 'manual';
    per_attribute_scores: Record<string, number>;
    findings: QualityFinding[];
    review_note: string | null;
    review: EpisodeReview | null;
    cost: CostEntry | null;
    execution_factors?: ExecutionFactors | null;
    updated_at: string;
}

export type EpisodeDecisionResult = EpisodeQualityResult & {
    review_sync: ReviewSyncResult;
};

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
        execution_weights?: Record<ExecutionFactorName, number>;
    };
    scorer_version: string;
    requires_rerun: boolean;
    previous_scorer_version: string | null;
    total_cost: number;
    cost_count: number;
}

export interface CleaningRun {
    run_id: string;
    status: 'queued' | 'running' | 'succeeded' | 'failed';
    summary: CleaningSummary;
}

export type TrainImpact = 'A' | 'B' | 'C' | 'D';
export type Fixability = 'auto' | 'manual' | 'external';

export interface BenefitRow {
    code: string;
    train_impact: TrainImpact;
    fixability: Fixability;
    repair_cost: number;
    severity: QualityFinding['severity'];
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
    | 'visual_quality'
    | 'sudden_change'
    | 'state_action_alignment'
    | 'extreme_value'
    | 'kinematic_consistency'
    | 'orientation_alignment'
    | 'metadata_completeness'
    | 'multimodal_alignment';

export type FilterStatus = 'passed' | 'review' | 'skipped';

export interface FilterFinding {
    code: string;
    severity: 'info' | 'warn' | 'error' | 'critical';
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

export interface FilterCheckResult {
    check_id:
        | 'camera_stream'
        | 'video_timing'
        | 'signal_integrity'
        | 'field_metadata'
        | 'instruction_consistency';
    status:
        | 'passed'
        | 'finding'
        | 'unconfigured'
        | 'unavailable'
        | 'indeterminate';
    scope: 'dataset' | 'episode';
    profile_id: string | null;
    profile_version: string | null;
    profile_digest: string | null;
    dictionary_id: string | null;
    dictionary_version: string | null;
    dictionary_digest: string | null;
    evaluated: number;
    total: number;
    samples: number;
    sampling_rate: number | null;
    reason: string;
    limitations: string[];
    event_ids: string[];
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
                severity: 'none' | 'warning' | 'critical';
                skipped_reason: string | null;
                limitation_reason?: string | null;
                semantics_version?: string | null;
            }
        >;
        critical_findings: FilterFinding[];
    }[];
    checks: FilterCheckResult[];
    consistency?: {
        consistent: boolean;
        inconsistencies: Array<Record<string, unknown>>;
    };
}

export interface FilterRun {
    run_id: string;
    status: 'succeeded' | 'failed';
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
        interpolation: 'nearest' | 'linear' | 'cubic';
        max_gap_fill_ms: number;
        timestamp_jitter_threshold_ms: number;
        enable_cross_modal: boolean;
        enable_vision_tactile: boolean;
        enable_action_vision: boolean;
        enable_audio_text: boolean;
        similarity_threshold: number;
        dtw_radius: number;
        device: 'cpu' | 'cuda';
    };
}

export interface CleaningRuleConfig {
    enabled_filter_stages: FilterStageId[];
    quality_weights: Record<string, number>;
    execution_weights: Record<ExecutionFactorName, number>;
}

export interface ScannedDataset {
    path: string;
    name: string;
    /** unmapped_hdf5 = 认得出是 HDF5 但没有可用的适配器, 正需要一份字段映射。 */
    kind: 'dataset' | 'unmapped_hdf5';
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
    kind: 'group' | 'dataset';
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

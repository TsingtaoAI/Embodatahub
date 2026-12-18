import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState, type CSSProperties, type PointerEvent as ReactPointerEvent } from "react";
import AlignmentPage from "./AlignmentPage";
import FieldMapPage from "./FieldMapPage";
import PathPicker from "./PathPicker";
import BenefitPage from "./BenefitPage";
import TrainingPage from "./TrainingPage";
import ScanPage from "./ScanPage";

import {
  archiveEpisodes,
  createMontage,
  createRecording,
  exportDataset,
  getArchiveState,
  getFilterDetail,
  getReportSignals,
  getVlmSettings,
  importDataset,
  listDatasetPaths,
  listFormats,
  listEpisodes,
  listProjectMissions,
  runPipelineStream,
  saveFilterConfig,
  saveVlmSettings,
  setArchiveMission as putArchiveMission,
  updateEpisodeDecision,
  uploadDataset,
  uploadFolder,
  uploadKinematicsUrdf,
  warmRecording,
  type ArchiveItem,
  type ArchiveState,
  type CleaningRuleConfig,
  type CleaningStatus,
  type CleaningSummary,
  type Episode,
  type EpisodeQualityResult,
  type EpisodeReview,
  type ExportResult,
  type FilterConfig,
  type FilterDetail,
  type FilterStageId,
  type FilterSummary,
  type FormatInfo,
  type MissionOption,
  type Project,
  type ReportGripperSeries,
  type ReportSignals,
  type ReviewAction,
  type ReviewStage,
  type StageDecision,
  type VisualQualityIncident,
  type VisualQualityMetricSample,
  type VlmSettings,
    apiUrl,
} from "./api";
import { languageStorageKey, readStoredLanguage, translations, type Language, type Translation } from "./i18n";
import RerunViewer from "./RerunViewer";
import "./styles.css";

const defaultPath = "";
const datasetPathPlaceholder = "Enter a local dataset path";
/** 下拉里只显示末段目录名（完整路径太长且 50 个共享同一前缀），完整路径放在 option value 里 */
const datasetOptionLabel = (path: string): string =>
  path.split("/").findLast(Boolean) ?? path;
const defaultVlmPrompt =
  "You are an automated robot episode evaluator. Return only JSON with success, score, and reason. Judge whether the task was successfully completed from the visual evidence.";

type ExportScope =
  | "selected"
  | "all"
  | "filtered"
  | "checked"
  | "status_passed"
  | "status_review"
  | "status_excluded";

type CleaningRunScope = "dataset" | "selected";

const defaultQualityPanelWidth = 300;
const minQualityPanelWidth = 220;
const maxQualityPanelWidth = 520;

const filterStageIds: FilterStageId[] = [
  "visual_quality",
  "sudden_change",
  "state_action_alignment",
  "extreme_value",
  "kinematic_consistency",
  "orientation_alignment",
  "metadata_completeness",
  "multimodal_alignment",
];

const defaultEnabledFilterStages: FilterStageId[] = [
  "visual_quality",
  "sudden_change",
  "state_action_alignment",
  "extreme_value",
  "metadata_completeness",
  "multimodal_alignment",
];

const defaultSidebarFilterCodes = [
  "visual_quality",
  "sudden_change",
  "state_action_alignment",
  "extreme_value",
  "metadata_completeness",
  "multimodal_alignment",
];

function hasOnlyDefaultSidebarFilters(filters: string[]) {
  return (
    filters.length === defaultSidebarFilterCodes.length &&
    defaultSidebarFilterCodes.every((filter) => filters.includes(filter))
  );
}

const defaultQualityWeights: Record<string, number> = {
  visual_quality: 1.5,
  sudden_change: 1.5,
  state_action_alignment: 1.5,
  extreme_value: 2,
  kinematic_consistency: 2,
  orientation_alignment: 1,
  metadata_completeness: 1,
  multimodal_alignment: 1.5,
  task_success: 2,
};

function isFilterStageId(value: string): value is FilterStageId {
  return filterStageIds.includes(value as FilterStageId);
}

function filterStageForFindingCode(code: string): FilterStageId | null {
  const stagesByFindingCode: Record<string, FilterStageId> = {
    visual_quality: "visual_quality",
    video_missing: "visual_quality",
    action_jump: "sudden_change",
    sudden_change: "sudden_change",
    time_sync: "state_action_alignment",
    state_action_alignment: "state_action_alignment",
    extreme_value: "extreme_value",
    kinematic_consistency: "kinematic_consistency",
    kinematic_consistency_unconfigured: "kinematic_consistency",
    orientation_alignment: "orientation_alignment",
    orientation_alignment_unconfigured: "orientation_alignment",
    metadata_completeness: "metadata_completeness",
  };
  return stagesByFindingCode[code] ?? null;
}

function issueTabsForQuality(
  quality: EpisodeQualityResult | null,
  filterSummary: FilterSummary | null,
) {
  const labels = new Map(filterSummary?.stages.map((stage) => [stage.id, stage.label]));
  const seen = new Set<FilterStageId>();
  return (quality?.findings ?? []).flatMap((finding) => {
    const stageId = filterStageForFindingCode(finding.code);
    if (!stageId || seen.has(stageId)) return [];
    seen.add(stageId);
    return [{ stageId, label: labels.get(stageId) ?? humanizeMetric(stageId) }];
  });
}

function clampPanelWidth(width: number) {
  return Math.min(maxQualityPanelWidth, Math.max(minQualityPanelWidth, width));
}

function findingFilters(_copy: Translation) {
  return [] as { code: string; label: string }[];
}

type QualityRuleId = FilterStageId | "task_success";

function dataFilters(copy: Translation): { id: QualityRuleId; stageId?: FilterStageId; label: string; code: string }[] {
  return [
    { id: "visual_quality", stageId: "visual_quality", label: copy.filters.visualQuality, code: "visual_quality" },
    { id: "sudden_change", stageId: "sudden_change", label: copy.filters.suddenChange, code: "sudden_change" },
    { id: "state_action_alignment", stageId: "state_action_alignment", label: copy.filters.stateActionAlignment, code: "state_action_alignment" },
    { id: "extreme_value", stageId: "extreme_value", label: copy.filters.extremeValue, code: "extreme_value" },
    { id: "metadata_completeness", stageId: "metadata_completeness", label: copy.filters.metadataCompleteness, code: "metadata_completeness" },
    { id: "kinematic_consistency", stageId: "kinematic_consistency", label: copy.filters.kinematicConsistency, code: "kinematic_consistency" },
    { id: "task_success", label: copy.filters.taskVlmValidity, code: "vlm_failed" },
    { id: "orientation_alignment", stageId: "orientation_alignment", label: copy.filters.orientationAlignment, code: "orientation_alignment" },
    { id: "multimodal_alignment", stageId: "multimodal_alignment", label: copy.filters.multimodalAlignment, code: "multimodal_alignment" },
  ];
}

function isKinematicsConfigured(config: FilterConfig["kinematics"] | null | undefined) {
  return Boolean(
    config?.urdf_path &&
    config.end_effector_link &&
    config.joint_names.length > 0 &&
    config.eef_position_indices.length > 0,
  );
}

function episodeLabel(index: number) {
  return `Episode ${index.toString().padStart(6, "0")}`;
}

function compactEpisodeLabel(index: number) {
  return `#${index.toString().padStart(6, "0")}`;
}

function scoreLabel(score: number | null, copy: Translation) {
  return score === null ? copy.status.unscored.toLowerCase() : `${Math.round(score * 100)} / 100`;
}

function subtaskTimeRange(startSeconds: number, endSeconds: number) {
  return `${startSeconds.toFixed(1)}-${endSeconds.toFixed(1)}s`;
}

function errorMessage(error: unknown) {
  if (!error) return null;
  return error instanceof Error ? error.message : String(error);
}

function statusLabel(status: CleaningStatus, copy: Translation) {
  return {
    passed: copy.status.passed,
    review: copy.status.review,
    excluded: copy.status.excluded,
    unscored: copy.status.unscored,
  }[status];
}

function pickEpisodeAfterCleaning(summary: CleaningSummary) {
  const review = summary.results.find((result) => result.status === "review");
  if (review) return review.episode_index;
  const scored = summary.results
    .filter((result) => result.score !== null)
    .sort((left, right) => (left.score ?? 1) - (right.score ?? 1));
  return scored[0]?.episode_index ?? summary.results[0]?.episode_index ?? null;
}

function pickNextEpisodeInStatus(
  summary: CleaningSummary,
  currentEpisodeIndex: number,
  status: CleaningStatus,
) {
  const inStatus = summary.results
    .filter((result) => result.status === status)
    .sort((left, right) => left.episode_index - right.episode_index);
  return (
    inStatus.find((result) => result.episode_index > currentEpisodeIndex)?.episode_index ??
    inStatus[0]?.episode_index ??
    null
  );
}

function resolveExportEpisodeIndexes(
  scope: ExportScope,
  episodes: Episode[],
  selected: number | null,
  checkedEpisodeIndexes: Set<number>,
  visibleEpisodes: Episode[],
  cleaningSummary: CleaningSummary | null,
) {
  if (scope === "selected") return selected === null ? [] : [selected];
  if (scope === "all") return episodes.map((episode) => episode.episode_index);
  if (scope === "filtered") return visibleEpisodes.map((episode) => episode.episode_index);
  if (scope === "checked") {
    const validIndexes = new Set(episodes.map((episode) => episode.episode_index));
    return [...checkedEpisodeIndexes]
      .filter((episodeIndex) => validIndexes.has(episodeIndex))
      .sort((left, right) => left - right);
  }
  const status = {
    status_passed: "passed",
    status_review: "review",
    status_excluded: "excluded",
  }[scope];
  if (!cleaningSummary || !status) return [];
  return cleaningSummary.results
    .filter((result) => result.status === status)
    .map((result) => result.episode_index)
    .sort((left, right) => left - right);
}

type RdsPage =
  | "quality"
  | "vlm"
  | "alignment"
  | "import"
  | "scan"
  | "fieldmap"
  | "benefit"
  | "training";

const RDS_PAGES: RdsPage[] = [
  "quality",
  "vlm",
  "alignment",
  "import",
  "scan",
  "fieldmap",
  "benefit",
  "training",
];

export default function App() {
  const queryClient = useQueryClient();
  const [language, setLanguageState] = useState<Language>(() => {
    // Check URL param first (from parent iframe), then localStorage
    const params = new URLSearchParams(globalThis.location.search);
    const langParameter = params.get("lang");
    if (langParameter === "zh" || langParameter === "en") return langParameter;
    return readStoredLanguage();
  });
  const [rdsPage, setRdsPage] = useState<RdsPage>(() => {
    const params = new URLSearchParams(globalThis.location.search);
    const pageParameter = params.get("page");
    if (pageParameter && (RDS_PAGES as string[]).includes(pageParameter)) return pageParameter as RdsPage;
    return "quality";
  });

  /** RSLStudio project UUID passed from parent via URL query param */
  const [projectUuid, setProjectUuid] = useState<string | null>(() => {
    const params = new URLSearchParams(globalThis.location.search);
    return params.get("projectUuid") || null;
  });
  const [projectName, setProjectName] = useState<string>("");

  const [path, setPath] = useState(defaultPath);
  const [importFormat, setImportFormat] = useState("auto");

  // Upload state
  const [uploadDragOver, setUploadDragOver] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);
  const [uploadFileName, setUploadFileName] = useState("");
  const [uploadError, setUploadError] = useState<string | null>(null);
  const uploadInputReference = useRef<HTMLInputElement>(null);
  const uploadFolderInputReference = useRef<HTMLInputElement>(null);

  const finishUpload = () => {
    setTimeout(() => {
      setUploading(false);
      setUploadFileName("");
      setUploadProgress(0);
    }, 2500);
  };

  const handleUploadSingleFile = async (file: File) => {
    setUploading(true);
    setUploadProgress(0);
    setUploadError(null);
    setUploadFileName(file.name);
    try {
      const result = await uploadDataset(file, (pct) => { setUploadProgress(pct); });
      setPath(result.path);
      setUploadProgress(100);
      finishUpload();
    } catch (error: unknown) {
      setUploadError(error instanceof Error ? error.message : "上传失败");
      setUploading(false);
    }
  };

  const handleUploadFolder = async (fileList: FileList) => {
    const files = [...fileList];
    if (files.length === 0) return;
    const topFolder = files[0].webkitRelativePath?.split("/")[0] || "dataset";
    setUploading(true);
    setUploadProgress(0);
    setUploadError(null);
    setUploadFileName(`${topFolder}/ (${files.length} 个文件)`);
    try {
      const result = await uploadFolder(files, topFolder, (pct) => { setUploadProgress(pct); });
      setPath(result.path);
      setUploadProgress(100);
      finishUpload();
    } catch (error: unknown) {
      setUploadError(error instanceof Error ? error.message : "上传失败");
      setUploading(false);
    }
  };

  const onUploadDragOver = (event: React.DragEvent) => {
    event.preventDefault();
    setUploadDragOver(true);
  };
  const onUploadDragLeave = () => { setUploadDragOver(false); };
  const onUploadDrop = async (event: React.DragEvent) => {
    event.preventDefault();
    setUploadDragOver(false);

    // 检测是否为文件夹拖放
    const items = event.dataTransfer.items;
    if (typeof items?.[0]?.webkitGetAsEntry === "function") {
      const entry = items[0].webkitGetAsEntry();
      if (entry?.isDirectory) {
        // 文件夹拖放 → 使用 folder input 获取完整 FileList 含路径
        const dt = new DataTransfer();
        for (let index = 0; index < event.dataTransfer.files.length; index++) {
          dt.items.add(event.dataTransfer.files[index]);
        }
        if (uploadFolderInputReference.current) {
          uploadFolderInputReference.current.files = dt.files;
          handleUploadFolder(dt.files);
        }
        return;
      }
    }

    // 单文件/压缩包拖放
    const file = event.dataTransfer.files?.[0];
    if (file) handleUploadSingleFile(file);
  };
  const onUploadInput = (event: React.ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (file) handleUploadSingleFile(file);
    if (event.target) event.target.value = "";
  };
  const onUploadFolderInput = (event: React.ChangeEvent<HTMLInputElement>) => {
    if (event.target.files && event.target.files.length > 0) {
      handleUploadFolder(event.target.files);
    }
    if (event.target) event.target.value = "";
  };
  const [exportFormat, setExportFormat] = useState("act_hdf5");
  const [exportOutputDir, setExportOutputDir] = useState("");
  const [exportScope, setExportScope] = useState<ExportScope>("selected");
  const [qualityPanelWidth, setQualityPanelWidth] = useState(defaultQualityPanelWidth);
  const [project, setProject] = useState<Project | null>(null);
  const [selected, setSelected] = useState<number | null>(null);
  const [checkedEpisodeIndexes, setCheckedEpisodeIndexes] = useState<Set<number>>(() => new Set());
  const [recordingUrl, setRecordingUrl] = useState<string | null>(null);
  const [replayReady, setReplayReady] = useState(false);
  const [exportedResult, setExportedResult] = useState<ExportResult | null>(null);
  const [montageUrl, setMontageUrl] = useState<string | null>(null);
  const [cleaningSummary, setCleaningSummary] = useState<CleaningSummary | null>(null);
  const [showCleaningReport, setShowCleaningReport] = useState(false);
  const [reportEpisodeIndex, setReportEpisodeIndex] = useState<number | null>(null);
  const [cleaningProgress, setCleaningProgress] = useState(0);
  const [cleaningRunScope, setCleaningRunScope] = useState<CleaningRunScope | null>(null);
  const [filterSummary, setFilterSummary] = useState<FilterSummary | null>(null);
  const [activeFilterStage, setActiveFilterStage] = useState<FilterStageId | null>(null);
  const [searchQuery, setSearchQuery] = useState("");
  const [activeFindingFilters, setActiveFindingFilters] = useState<string[]>([]);
  const [enabledFilterStages, setEnabledFilterStages] = useState<FilterStageId[]>(() => [...defaultEnabledFilterStages]);
  const [qualityWeights, setQualityWeights] = useState<Record<string, number>>(() => ({ ...defaultQualityWeights }));
  const [kinematicsConfigured, setKinematicsConfigured] = useState(false);
  const [vlmSettingsDirty, setVlmSettingsDirty] = useState(false);
  const [vlmSettings, setVlmSettings] = useState<VlmSettings>({
    enabled: false,
    provider: "OpenAI",
    model: "gpt-4o-mini",
    api_base_url: null,
    prompt: defaultVlmPrompt,
    sample_frames: 4,
  });
  // 归档面板选的 mission 与上一次归档的结果。mission 同时会 PUT 到后端的 archive_state.json,
  // 「通过即传」的 sweep 认的就是那一份 —— 这里只是把界面同步过去。
  const [archiveMission, setArchiveMission] = useState<string | null>(null);
  const [archiveRun, setArchiveRun] = useState<ArchiveItem[] | null>(null);
  const copy = translations[language];

  // Listen for dataset path from parent (via URL query param or postMessage)
  useEffect(() => {
    const params = new URLSearchParams(globalThis.location.search);
    const datasetParameter = params.get("dataset");
    if (datasetParameter) {
      setPath(datasetParameter);
    }
    const projectUuidParameter = params.get("projectUuid");
    if (projectUuidParameter && !projectUuid) {
      setProjectUuid(projectUuidParameter);
    }
    const projectNameParameter = params.get("projectName");
    if (projectNameParameter) {
      setProjectName(projectNameParameter);
    }
    const langParameter = params.get("lang");
    if (langParameter === "zh" || langParameter === "en") {
      setLanguage(langParameter);
    }

    const handleMessage = (event: MessageEvent) => {
      if (event.data?.type === "rds-parent-origin" && // Parent sent its origin — respond with ready signal
        event.source && "postMessage" in event.source) {
          (event.source as Window).postMessage(
            { type: "rds-ready" },
            { targetOrigin: event.origin },
          );
        }
      if (event.data?.type === "rds-set-token") {
        // Auth token received from parent (reserved for future use)
        console.info("[RDS] Auth token received from parent");
      }
    };

    window.addEventListener("message", handleMessage);
    return () => { window.removeEventListener("message", handleMessage); };
  }, []);
  const setLanguage = (nextLanguage: Language) => {
    setLanguageState(nextLanguage);
    if (typeof globalThis.localStorage?.setItem === "function") {
      globalThis.localStorage.setItem(languageStorageKey, nextLanguage);
    }
  };

  const formatsQuery = useQuery({
    queryKey: ["formats"],
    queryFn: listFormats,
  });
  const datasetPathsQuery = useQuery({
    queryKey: ["dataset-paths"],
    queryFn: listDatasetPaths,
    staleTime: 60_000,
  });
  const datasetPaths = datasetPathsQuery.data ?? [];
  const importMutation = useMutation({
    mutationFn: () => importDataset(path, importFormat, projectUuid ?? undefined),
    onSuccess: (value) => {
      setProject(value);
      setSelected(0);
      setCheckedEpisodeIndexes(new Set());
      setRecordingUrl(null);
      setReplayReady(false);
      setExportedResult(null);
      setCleaningSummary(null);
      setShowCleaningReport(false);
      setReportEpisodeIndex(null);
      setFilterSummary(null);
      setActiveFilterStage(null);
      setRdsPage("quality");
      setArchiveMission(null);
      setArchiveRun(null);
      const configuredKinematics = isKinematicsConfigured(value.filter_config?.kinematics);
      setActiveFindingFilters([
        ...defaultSidebarFilterCodes,
        ...(configuredKinematics ? ["kinematic_consistency"] : []),
        ...(vlmSettings.enabled ? ["vlm_failed"] : []),
      ]);
      const savedEnabledStages = value.filter_config?.enabled_filter_stages?.filter(isFilterStageId) ?? defaultEnabledFilterStages;
      setEnabledFilterStages([...new Set(
        configuredKinematics
          ? [...savedEnabledStages, "kinematic_consistency"]
          : savedEnabledStages.filter((stageId) => stageId !== "kinematic_consistency"),
      )]);
      setQualityWeights({ ...defaultQualityWeights });
      setKinematicsConfigured(configuredKinematics);
    },
  });
  const episodesQuery = useQuery({
    queryKey: ["episodes", project?.id],
    queryFn: () => listEpisodes(project!.id),
    enabled: Boolean(project),
  });
  const cleaningMutation = useMutation({
    mutationFn: async (episodeIndexes?: number[]) => {
      const activeQualityWeights = Object.fromEntries(
        enabledFilterStages.map((stageId) => [stageId, qualityWeights[stageId] ?? 1]),
      );
      if (vlmSettingsDirty && vlmSettings.enabled) {
        activeQualityWeights.task_success = qualityWeights.task_success ?? 2;
      }
      const ruleConfig: CleaningRuleConfig = {
        enabled_filter_stages: enabledFilterStages,
        quality_weights: activeQualityWeights,
      };
      return runPipelineStream(project!.id, vlmSettingsDirty ? vlmSettings : undefined, episodeIndexes, ruleConfig, (progress) => {
        const ratio = progress.total > 0 ? progress.completed / progress.total : 0;
        const pct = progress.phase === "filters" ? 50 * ratio : 50 + 50 * ratio;
        setCleaningProgress(Math.min(100, Math.max(0, Math.round(pct))));
      });
    },
    onMutate: (episodeIndexes) => {
      setCleaningProgress(0);
      setCleaningRunScope(episodeIndexes ? "selected" : "dataset");
    },
    onSuccess: ({ cleaning, filters }, episodeIndexes) => {
      const nextSelected = pickEpisodeAfterCleaning(cleaning.summary);
      const isDatasetReport =
        episodeIndexes === undefined &&
        cleaning.summary.total === project?.dataset.total_episodes;
      setCleaningSummary(cleaning.summary);
      setFilterSummary(filters.summary);
      setSelected(nextSelected);
      setRecordingUrl(null);
      setReplayReady(!isDatasetReport && nextSelected !== null);
      setShowCleaningReport(isDatasetReport);
      setExportedResult(null);
      setCleaningProgress(0);
    },
    onError: () => { setCleaningProgress(0); },
    onSettled: () => { setCleaningRunScope(null); },
  });
  const vlmSettingsMutation = useMutation({
    mutationFn: (settings: VlmSettings) => saveVlmSettings(project!.id, settings),
    onSuccess: (settings) => {
      setVlmSettings(settings);
      setVlmSettingsDirty(false);
      if (project) {
        queryClient.setQueryData(["vlm-settings", project.id], settings);
      }
    },
  });
  const vlmSettingsQuery = useQuery({
    queryKey: ["vlm-settings", project?.id],
    queryFn: () => getVlmSettings(project!.id),
    // 只在这一页才拉：进页面时取一次服务端已存的配置，离开后重进会再取（staleTime 为 0）。
    // 本地改过（dirty）时不覆盖面板 —— 这个判断放在下面的 effect 里，
    // 否则每次改完 dirty 回落都会让查询重新启用并多打一次无谓的请求。
    enabled: Boolean(project && rdsPage === "vlm"),
  });
  const recordingMutation = useMutation({
    mutationFn: (episodeIndex: number) => createRecording(project!.id, episodeIndex),
    // 后端返回的是根绝对路径 /api/artifacts/...，必须补上子应用挂载前缀（apiUrl）；
    // 直接用会命中主站 NestJS（版本中间件返 426），Rerun 就取不到 .rrd。
    onSuccess: ({ recording_url }) => { setRecordingUrl(apiUrl(recording_url)); },
  });
  const recordingWarmMutation = useMutation({
    mutationFn: (episodeIndex: number) => warmRecording(project!.id, episodeIndex),
  });
  const urdfUploadMutation = useMutation({
    mutationFn: (file: File) => uploadKinematicsUrdf(project!.id, file),
    onSuccess: () => filterDetailQuery.refetch(),
  });
  const filterConfigMutation = useMutation({
    mutationFn: (config: Partial<FilterConfig>) => saveFilterConfig(project!.id, config),
    onSuccess: (config) => {
      const configured = isKinematicsConfigured(config.kinematics);
      setKinematicsConfigured(configured);
      setEnabledFilterStages((current) => {
        const withoutKinematics = current.filter((stageId) => stageId !== "kinematic_consistency");
        return configured ? [...withoutKinematics, "kinematic_consistency"] : withoutKinematics;
      });
      setActiveFindingFilters((current) => {
        const withoutKinematics = current.filter((filter) => filter !== "kinematic_consistency");
        return configured ? [...withoutKinematics, "kinematic_consistency"] : withoutKinematics;
      });
      filterDetailQuery.refetch();
    },
  });
  const exportMutation = useMutation({
    mutationFn: (requestedEpisodeIndexes?: number[]) => {
      const episodeIndexes = requestedEpisodeIndexes ?? exportEpisodeIndexes;
      if (episodeIndexes.length === 0) {
        throw new Error("Select at least one episode to export");
      }
      return exportDataset(project!.id, episodeIndexes, exportFormat, exportOutputDir);
    },
    onMutate: () => { setExportedResult(null); },
    onSuccess: (result) => { setExportedResult(result); },
  });
  const montageMutation = useMutation({
    mutationFn: () => {
      if (selected === null) throw new Error("Select an episode first");
      return createMontage(project!.id, selected);
    },
    onMutate: () => { setMontageUrl(null); },
    // 后端返回根绝对 /api/artifacts/...，必须补子应用挂载前缀；直接请求根路径会命中 NestJS 返 426。
    onSuccess: ({ montage_url }) => { setMontageUrl(apiUrl(montage_url)); },
  });
  const archiveQuery = useQuery({
    queryKey: ["archive", project?.id],
    queryFn: () => getArchiveState(project!.id),
    enabled: Boolean(project),
    // 后台 sweep(approve / 自动评分之后)是异步跑的, 界面得自己回来问 —— 否则徽标一直
    // 停在「未归档」, 只有手动刷新才动。判据是「本地有通过的集数尚未出现在归档状态里」,
    // 归档追平后自动停轮询; 也不需要任何 mutation 回调去手动触发重取。
    refetchInterval: (query) => {
      const accounted = new Set(
        ((query.state.data)?.items ?? []).map((item) => item.episode_index),
      );
      const pending = (cleaningSummary?.results ?? []).filter(
        (result) => result.status === "passed" && !accounted.has(result.episode_index),
      ).length;
      return pending > 0 ? 4000 : false;
    },
  });
  const missionsQuery = useQuery({
    queryKey: ["missions", project?.id, projectUuid],
    queryFn: () => listProjectMissions(project!.id, projectUuid),
    enabled: Boolean(project),
    staleTime: 5 * 60_000,
  });
  const archiveMissionMutation = useMutation({
    mutationFn: (missionUuid: string) => putArchiveMission(project!.id, missionUuid),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["archive", project?.id] }),
  });
  const archiveMutation = useMutation({
    mutationFn: ({ episodeIndexes, force }: { episodeIndexes: number[]; force?: boolean }) => {
      if (!archiveMission) throw new Error(copy.archive.chooseMission);
      return archiveEpisodes(project!.id, episodeIndexes, archiveMission, {
        projectUuid,
        force,
      });
    },
    onMutate: () => { setArchiveRun(null); },
    onSuccess: ({ results }) => {
      setArchiveRun(results);
      queryClient.invalidateQueries({ queryKey: ["archive", project?.id] });
    },
  });
  const workspaceStyle = {
    "--quality-panel-width": `${qualityPanelWidth}px`,
  } as CSSProperties & Record<"--quality-panel-width", string>;
  const resizeQualityPanel = (event: ReactPointerEvent<HTMLDivElement>) => {
    event.preventDefault();
    event.currentTarget.setPointerCapture?.(event.pointerId);
    const startX = event.clientX;
    const startWidth = qualityPanelWidth;
    const onPointerMove = (moveEvent: PointerEvent) => {
      if (!Number.isFinite(moveEvent.clientX)) return;
      setQualityPanelWidth(clampPanelWidth(startWidth + startX - moveEvent.clientX));
    };
    const onPointerUp = () => {
      document.removeEventListener("pointermove", onPointerMove);
      document.removeEventListener("pointerup", onPointerUp);
    };
    document.addEventListener("pointermove", onPointerMove);
    document.addEventListener("pointerup", onPointerUp);
  };

  const qualityByEpisode = useMemo(
    () => new Map(cleaningSummary?.results.map((result) => [result.episode_index, result])),
    [cleaningSummary],
  );
  const selectedEpisode = useMemo(
    () => episodesQuery.data?.find((episode) => episode.episode_index === selected) ?? null,
    [episodesQuery.data, selected],
  );
  const selectedQuality = selected === null ? null : qualityByEpisode.get(selected) ?? null;
  const selectedIssueTabs = useMemo(
    () => issueTabsForQuality(selectedQuality, filterSummary),
    [filterSummary, selectedQuality],
  );
  const filterDetailQuery = useQuery({
    queryKey: ["filter-detail", project?.id, activeFilterStage, selected],
    queryFn: () => getFilterDetail(project!.id, activeFilterStage!, selected!),
    enabled: Boolean(project && activeFilterStage && selected !== null),
  });
  const selectedFilterDetail = filterDetailQuery.data ?? null;
  const formats = formatsQuery.data ?? [];
  const importFormats = formats.filter((format) => format.can_import);
  const exportFormats = formats.filter((format) => format.can_export);
  const episodes = episodesQuery.data ?? [];
  const reportSignalsQuery = useQuery({
    queryKey: ["report-signals", project?.id, reportEpisodeIndex],
    queryFn: () => getReportSignals(project!.id, reportEpisodeIndex!),
    enabled: showCleaningReport && Boolean(project) && reportEpisodeIndex !== null,
    staleTime: Number.POSITIVE_INFINITY,
  });
  const visibleEpisodes = useMemo(
    () =>
      episodes.filter((episode) =>
        episodeMatchesFilters(
          episode,
          qualityByEpisode.get(episode.episode_index),
          searchQuery,
          activeFindingFilters,
          filterSummary,
        ),
      ),
    [activeFindingFilters, episodes, filterSummary, qualityByEpisode, searchQuery],
  );
  const exportEpisodeIndexes = useMemo(
    () =>
      resolveExportEpisodeIndexes(
        exportScope,
        episodes,
        selected,
        checkedEpisodeIndexes,
        visibleEpisodes,
        cleaningSummary,
      ),
    [checkedEpisodeIndexes, cleaningSummary, episodes, exportScope, selected, visibleEpisodes],
  );
  const archiveByEpisode = useMemo(() => {
    const map = new Map<number, "archived" | "failed">();
    for (const item of archiveQuery.data?.items ?? []) {
      map.set(item.episode_index, item.status);
    }
    return map;
  }, [archiveQuery.data]);
  useEffect(() => {
    // 服务端那份是唯一真相(后台 sweep 也写它) ⇒ 每次拉回来都让界面跟过去。
    if (archiveQuery.data) setArchiveMission(archiveQuery.data.mission_uuid);
  }, [archiveQuery.data]);
  useEffect(() => {
    if (vlmSettingsQuery.data && !vlmSettingsDirty) {
      setVlmSettings(vlmSettingsQuery.data);
    }
  }, [vlmSettingsDirty, vlmSettingsQuery.data]);
  useEffect(() => {
    if (episodes.length === 0) return;
    const indexes = episodes.map((episode) => episode.episode_index);
    if (reportEpisodeIndex === null || !indexes.includes(reportEpisodeIndex)) {
      setReportEpisodeIndex(Math.min(...indexes));
    }
  }, [episodes, reportEpisodeIndex]);
  const updateRuleWeight = (key: string, value: number) => {
    setQualityWeights((current) => ({ ...current, [key]: value }));
  };
  const toggleCheckedEpisode = (episodeIndex: number) => {
    setCheckedEpisodeIndexes((current) => {
      const next = new Set(current);
      if (next.has(episodeIndex)) {
        next.delete(episodeIndex);
      } else {
        next.add(episodeIndex);
      }
      return next;
    });
    setExportedResult(null);
  };
  const toggleCheckedEpisodes = (episodeIndexes: number[]) => {
    if (episodeIndexes.length === 0) return;
    setCheckedEpisodeIndexes((current) => {
      const next = new Set(current);
      const allSelected = episodeIndexes.every((episodeIndex) => next.has(episodeIndex));
      for (const episodeIndex of episodeIndexes) {
        if (allSelected) {
          next.delete(episodeIndex);
        } else {
          next.add(episodeIndex);
        }
      }
      return next;
    });
    setExportedResult(null);
  };
  const updateVlmSettings = (nextSettings: VlmSettings) => {
    setVlmSettingsDirty(true);
    setVlmSettings(nextSettings);
    setActiveFindingFilters((current) => {
      const withoutVlm = current.filter((filter) => filter !== "vlm_failed");
      return nextSettings.enabled ? [...withoutVlm, "vlm_failed"] : withoutVlm;
    });
    if (project) {
      vlmSettingsMutation.mutate(nextSettings);
    }
  };
  const toggleFindingFilter = (code: string) => {
    setActiveFindingFilters((current) =>
      current.includes(code)
        ? current.filter((filter) => filter !== code)
        : [...current, code],
    );
  };
  const selectEpisode = (episodeIndex: number) => {
    setSelected(episodeIndex);
    setActiveFilterStage(null);
    setRecordingUrl(null);
    setExportedResult(null);
    setReplayReady(true);
    setShowCleaningReport(false);
    recordingWarmMutation.mutate(episodeIndex);
  };
  const buildReplay = (episodeIndex: number) => {
    setRecordingUrl(null);
    setReplayReady(true);
    // 清洗报告页与筛选详情页都盖在 viewer-stage 之上,不关掉就永远看不到 replay
    setShowCleaningReport(false);
    setActiveFilterStage(null);
    recordingMutation.mutate(episodeIndex);
  };
  const replayEpisode = (episodeIndex: number) => {
    selectEpisode(episodeIndex);
    buildReplay(episodeIndex);
  };
  const openInspectionMode = () => {
    setShowCleaningReport(false);
  };
  const openReportMode = () => {
    setActiveFilterStage(null);
    setRecordingUrl(null);
    setReplayReady(false);
    setShowCleaningReport(true);
  };
  const decisionMutation = useMutation({
    mutationFn: ({ episodeIndex, action }: { episodeIndex: number; action: ReviewAction }) =>
      updateEpisodeDecision(project!.id, episodeIndex, { action }),
    onSuccess: (updated, variables) => {
      // 批准会在后台触发一次归档 sweep。这里不立刻追加重取 —— 刷新后的状态由
      // archiveQuery 的 refetchInterval 轮询兜住(它按本地的 passed 集数判断是否有活要干)。
      const originalStatus =
        cleaningSummary?.results.find((result) => result.episode_index === updated.episode_index)?.status ?? null;
      const updatedSummary = cleaningSummary
        ? summarizeCleaning({
            ...cleaningSummary,
            results: cleaningSummary.results.map((result) =>
              result.episode_index === updated.episode_index ? updated : result,
            ),
          })
        : null;
      setCleaningSummary(updatedSummary);
      // 核验不改 status, 所以不跳走 —— 用户下一步必然是「批准 / 驳回」, 跳走反而要再找回来。
      if (variables.action === "verify") return;
      if (!updatedSummary || !originalStatus) return;
      const nextEpisode = pickNextEpisodeInStatus(updatedSummary, updated.episode_index, originalStatus);
      if (nextEpisode === null) return;
      replayEpisode(nextEpisode);
    },
  });
  const operationError =
    exportMutation.error ??
    montageMutation.error ??
    recordingMutation.error ??
    decisionMutation.error ??
    vlmSettingsMutation.error ??
    urdfUploadMutation.error ??
    filterConfigMutation.error ??
    cleaningMutation.error;

  return (
    <main className="app-shell">
      <header className="topbar">
        <div>
          <span className="eyebrow">{copy.topbar.eyebrow}</span>
          <h1></h1>
        </div>
        <nav className="rds-nav" role="tablist" aria-label="RDS pages">
          <button
            type="button"
            role="tab"
            aria-selected={rdsPage === "quality"}
            className={rdsPage === "quality" ? "active" : ""}
            onClick={() => { setRdsPage("quality"); }}
          >
            {copy.topbar.qualityInspection}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={rdsPage === "vlm"}
            className={rdsPage === "vlm" ? "active" : ""}
            onClick={() => { setRdsPage("vlm"); }}
          >
            {copy.topbar.vlmSettings}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={rdsPage === "alignment"}
            className={rdsPage === "alignment" ? "active" : ""}
            onClick={() => { setRdsPage("alignment"); }}
          >
            {copy.topbar.alignment}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={rdsPage === "import"}
            className={rdsPage === "import" ? "active" : ""}
            onClick={() => { setRdsPage("import"); }}
          >
            {copy.topbar.importDataset}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={rdsPage === "scan"}
            className={rdsPage === "scan" ? "active" : ""}
            onClick={() => { setRdsPage("scan"); }}
          >
            {copy.topbar.scan}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={rdsPage === "fieldmap"}
            className={rdsPage === "fieldmap" ? "active" : ""}
            onClick={() => { setRdsPage("fieldmap"); }}
          >
            {copy.topbar.fieldMap}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={rdsPage === "benefit"}
            className={rdsPage === "benefit" ? "active" : ""}
            onClick={() => { setRdsPage("benefit"); }}
          >
            {copy.topbar.benefit}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={rdsPage === "training"}
            className={rdsPage === "training" ? "active" : ""}
            onClick={() => { setRdsPage("training"); }}
          >
            {copy.topbar.training}
          </button>
        </nav>
        <div className="topbar-actions">
          <div className="language-toggle" aria-label="Language">
            <button
              type="button"
              className={language === "en" ? "active" : ""}
              onClick={() => { setLanguage("en"); }}
            >
              {copy.language.english}
            </button>
            <button
              type="button"
              className={language === "zh" ? "active" : ""}
              onClick={() => { setLanguage("zh"); }}
            >
              {copy.language.chinese}
            </button>
          </div>
          <span className="status-dot">{copy.topbar.local}</span>
        </div>
      </header>

      {rdsPage === "alignment" ? (
        <AlignmentPage
          copy={copy}
          projectId={project?.id ?? null}
        />
      ) : rdsPage === "benefit" ? (
        <BenefitPage copy={copy} projectId={project?.id ?? null} />
      ) : rdsPage === "training" ? (
        <TrainingPage copy={copy} projectId={project?.id ?? null} />
      ) : rdsPage === "scan" ? (
        <ScanPage
          copy={copy}
          onOpenFieldMap={(target) => {
            setPath(target);
            setRdsPage("fieldmap");
          }}
          onImportDataset={(target) => {
            setPath(target);
            setRdsPage("import");
          }}
        />
      ) : rdsPage === "fieldmap" ? (
        <FieldMapPage
          copy={copy}
          initialPath={path}
          onImportDataset={(target) => {
            setPath(target);
            setRdsPage("import");
          }}
        />
      ) : rdsPage === "vlm" ? (
        <section className="vlm-settings-page">
          <VlmSettingsPanel
            copy={copy}
            settings={vlmSettings}
            onChange={updateVlmSettings}
          />
        </section>
      ) : rdsPage === "import" ? (
        <section className="import-page">
          {/* Project context indicator */}
          {projectUuid && (
            <div className="project-context">
              <span>
                {projectName
                  ? `📁 ${copy.import.linkedProject}: ${projectName}`
                  : `📁 ${copy.import.linkedProjectId}: ${projectUuid.slice(0, 8)}...`}
              </span>
            </div>
          )}
          {/* Upload zone */}
          <div
            className={`upload-zone${uploadDragOver ? " dragover" : ""}${uploading ? " uploading" : ""}${uploadProgress === 100 && !uploading ? " success" : ""}${uploadError ? " error" : ""}`}
            onDragOver={onUploadDragOver}
            onDragLeave={onUploadDragLeave}
            onDrop={onUploadDrop}
          >
            <input
              ref={uploadInputReference}
              type="file"
              accept=".zip,.tar.gz,.tgz,.hdf5,.h5,.zarr.zip"
              hidden
              onChange={onUploadInput}
            />
            <input
              ref={uploadFolderInputReference}
              type="file"
              // @ts-expect-error webkitdirectory 不是标准 DOM 属性
              webkitdirectory=""
              directory=""
              hidden
              onChange={onUploadFolderInput}
            />
            {uploading ? (
              <>
                <div className="upload-zone-icon">📤</div>
                <div className="upload-zone-text">{copy.import.uploading} {uploadFileName} ({uploadProgress}%)</div>
                <div className="upload-progress-bar">
                  <div className="upload-progress-bar-fill" style={{ width: `${uploadProgress}%` }} />
                </div>
              </>
            ) : uploadError ? (
              <>
                <div className="upload-zone-icon">❌</div>
                <div className="upload-zone-text">{copy.import.uploadFailed}: {uploadError}</div>
              </>
            ) : uploadProgress === 100 ? (
              <>
                <div className="upload-zone-icon">✅</div>
                <div className="upload-zone-text">{copy.import.uploadSuccess} — {uploadFileName}</div>
              </>
            ) : (
              <>
                <div className="upload-zone-icon">📁</div>
                <div className="upload-zone-text">{copy.import.uploadHint}</div>
                <div className="upload-zone-actions">
                  <button
                    type="button"
                    className="upload-zone-btn"
                    onClick={(e) => { e.stopPropagation(); uploadInputReference.current?.click(); }}
                  >
                    📄 选择文件
                  </button>
                  <button
                    type="button"
                    className="upload-zone-btn"
                    onClick={(e) => { e.stopPropagation(); uploadFolderInputReference.current?.click(); }}
                  >
                    📂 选择文件夹
                  </button>
                </div>
              </>
            )}
          </div>

          <div className="import-bar">
            <label>
              <span>{copy.import.availableDatasets}</span>
              <select
                aria-label={copy.import.availableDatasets}
                value={datasetPaths.includes(path) ? path : ""}
                onChange={(event) => {
                  if (event.target.value) setPath(event.target.value);
                }}
              >
                <option value="">{copy.import.chooseDataset}</option>
                {datasetPaths.map((p) => (
                  <option key={p} value={p}>
                    {datasetOptionLabel(p)}
                  </option>
                ))}
              </select>
            </label>
            <PathPicker
              copy={copy}
              label={copy.import.datasetPath}
              value={path}
              placeholder={datasetPathPlaceholder}
              variant="host"
              onChange={setPath}
            />
            <label>
              <span>{copy.import.importFormat}</span>
              <select
                aria-label={copy.import.importFormat}
                value={importFormat}
                onChange={(event) => { setImportFormat(event.target.value); }}
              >
                <option value="auto">{copy.import.autoDetect}</option>
                {importFormats.map((format) => (
                  <option key={format.id} value={format.id}>
                    {format.label}
                  </option>
                ))}
              </select>
            </label>
            <button
              onClick={() => { importMutation.mutate(); }}
              disabled={importMutation.isPending || cleaningMutation.isPending || !path.trim()}
            >
              {importMutation.isPending ? copy.import.scanning : copy.import.importDataset}
            </button>
            {importMutation.error && <p className="error">{importMutation.error.message}</p>}
          </div>
        </section>
      ) : null}

      {rdsPage === "quality" && (
        project ? (
        <>
          <section className="dataset-strip">
            <div><span>{copy.dataset.format}</span><strong>{project.dataset.format} · {project.dataset.version}</strong></div>
            <div><span>{copy.dataset.dataset}</span><strong>{project.dataset.total_episodes} {copy.dataset.episodes}</strong></div>
            <div><span>{copy.dataset.frames}</span><strong>{project.dataset.total_frames.toLocaleString()}</strong></div>
            <div><span>{copy.dataset.rate}</span><strong>{project.dataset.fps} Hz</strong></div>
            <div>
              <span>{copy.dataset.cleaning}</span>
              <strong>
                {cleaningMutation.isPending
                  ? copy.dataset.cleaningProgress(cleaningProgress)
                  : cleaningSummary
                  ? `${cleaningSummary.review_count} ${copy.dataset.review}`
                  : copy.dataset.notRun}
              </strong>
            </div>
          </section>

          <section className={showCleaningReport ? "workspace report-mode" : "workspace"} style={workspaceStyle}>
            <aside className="episode-panel">
              <div className="panel-heading">
                <span>Episodes</span>
                <small>{episodesQuery.data?.length ?? 0} {copy.dataset.indexed}</small>
              </div>
              <div className="episode-list">
                <EpisodeNavigation
                  copy={copy}
                  episodes={episodes}
                  visibleEpisodes={visibleEpisodes}
                  qualityByEpisode={qualityByEpisode}
                  archiveByEpisode={archiveByEpisode}
                  selected={selected}
                  checkedEpisodeIndexes={checkedEpisodeIndexes}
                  searchQuery={searchQuery}
                  activeFindingFilters={activeFindingFilters}
                  filterSummary={filterSummary}
                  activeFilterStage={activeFilterStage}
                  enabledFilterStages={enabledFilterStages}
                  taskSuccessEnabled={vlmSettings.enabled}
                  kinematicsConfigured={kinematicsConfigured}
                  weights={qualityWeights}
                  onSearchChange={setSearchQuery}
                  onToggleFindingFilter={toggleFindingFilter}
                  onOpenFilter={(stageId) => {
                    setActiveFilterStage(stageId);
                    setShowCleaningReport(false);
                    setRecordingUrl(null);
                    setExportedResult(null);
                  }}
                  onWeightChange={updateRuleWeight}
                  onToggleChecked={toggleCheckedEpisode}
                  onToggleGroupChecked={toggleCheckedEpisodes}
                  onSelect={(episodeIndex) => { selectEpisode(episodeIndex); }}
                />
              </div>
            </aside>

            <section className="viewer-panel">
              <div className="viewer-toolbar">
                <div>
                  <span className="eyebrow">{copy.viewer.inspect}</span>
                  <h2>{selectedEpisode ? episodeLabel(selectedEpisode.episode_index) : copy.viewer.fallbackEpisode}</h2>
                </div>
                <div className="actions">
                  <button
                    className="secondary has-progress"
                    disabled={cleaningMutation.isPending}
                    onClick={() => { cleaningMutation.mutate(); }}
                  >
                    {cleaningMutation.isPending && cleaningRunScope === "dataset"
                      ? copy.viewer.cleaningDataset
                      : copy.viewer.runCleaning}
                    {cleaningMutation.isPending && (
                      <i className="button-progress-line" style={{ left: `${cleaningProgress}%` }} />
                    )}
                  </button>
                  <button
                    className="secondary"
                    disabled={selected === null || recordingMutation.isPending}
                    onClick={() => selected !== null && buildReplay(selected)}
                  >
                    {recordingMutation.isPending ? copy.viewer.buildingReplay : copy.viewer.replay}
                  </button>
                  {/* 报告已经打开时这个按钮就是个死点（点了只重渲染同一页），所以只在报告关着时露出 */}
                  {cleaningSummary && !showCleaningReport && (
                    <button
                      className="secondary"
                      type="button"
                      onClick={openReportMode}
                    >
                      {copy.report.viewReport}
                    </button>
                  )}
                </div>
              </div>

              <ExportPanel
                copy={copy}
                formats={exportFormats}
                selectedFormat={exportFormat}
                outputDir={exportOutputDir}
                scope={exportScope}
                exportCount={exportEpisodeIndexes.length}
                checkedCount={checkedEpisodeIndexes.size}
                cleaningReady={Boolean(cleaningSummary)}
                pending={exportMutation.isPending}
                disabled={exportMutation.isPending || exportEpisodeIndexes.length === 0}
                onFormatChange={setExportFormat}
                onOutputDirChange={setExportOutputDir}
                onScopeChange={setExportScope}
                onExport={() => { exportMutation.mutate(); }}
                montagePending={montageMutation.isPending}
                montageDisabled={montageMutation.isPending || selected === null}
                montageUrl={montageUrl}
                onMontage={() => { montageMutation.mutate(); }}
              />
              <ArchivePanel
                copy={copy}
                missions={missionsQuery.data?.missions ?? []}
                missionsPending={missionsQuery.isLoading}
                missionsError={missionsQuery.error}
                missionUuid={archiveMission}
                pending={archiveMutation.isPending}
                state={archiveQuery.data ?? null}
                run={archiveRun}
                error={archiveMutation.error}
                checkedCount={checkedEpisodeIndexes.size}
                onMissionChange={(missionUuid) => {
                  setArchiveMission(missionUuid);
                  archiveMissionMutation.mutate(missionUuid);
                }}
                onArchive={() =>
                  { archiveMutation.mutate({ episodeIndexes: [...checkedEpisodeIndexes] }); }
                }
              />
              <OperationError error={operationError} />

              <div className="viewer-stage viewer-stage-scroll">
                {showCleaningReport && cleaningSummary ? (
                  <CleaningReportDashboard
                    copy={copy}
                    project={project}
                    episodes={episodes}
                    summary={cleaningSummary}
                    filterSummary={filterSummary}
                    reportEpisodeIndex={reportEpisodeIndex}
                    reportSignals={reportSignalsQuery.data ?? null}
                    reportSignalsPending={reportSignalsQuery.isLoading}
                    reportSignalsError={reportSignalsQuery.error}
                    exportPending={exportMutation.isPending}
                    exportError={exportMutation.error}
                    exportedResult={exportedResult}
                    onInspect={openInspectionMode}
                    onReportEpisodeChange={setReportEpisodeIndex}
                    onSelect={(episodeIndex) => {
                      setShowCleaningReport(false);
                      selectEpisode(episodeIndex);
                    }}
                    onDownload={() =>
                      { downloadCleaningReport(
                        project,
                        episodes,
                        cleaningSummary,
                        filterSummary,
                        reportSignalsQuery.data ?? null,
                        reportSignalsQuery.error,
                      ); }
                    }
                    onExportClean={() =>
                      { exportMutation.mutate(
                        cleaningSummary.results
                          .filter((result) => result.status === "passed")
                          .map((result) => result.episode_index)
                          .sort((left, right) => left - right),
                      ); }
                    }
                  />
                ) : activeFilterStage ? (
                  <div className="filter-detail-shell">
                    {selectedIssueTabs.length > 0 && (
                      <div className="episode-issue-tabs" role="tablist" aria-label="Episode issues">
                        {selectedIssueTabs.map((tab) => (
                          <button
                            type="button"
                            role="tab"
                            aria-selected={tab.stageId === activeFilterStage}
                            className={tab.stageId === activeFilterStage ? "active" : ""}
                            key={tab.stageId}
                            onClick={() => { setActiveFilterStage(tab.stageId); }}
                          >
                            {tab.label}
                          </button>
                        ))}
                      </div>
                    )}
                    <FilterDetailView
                      copy={copy}
                      projectId={project.id}
                      detail={selectedFilterDetail}
                      pending={filterDetailQuery.isLoading}
                      error={filterDetailQuery.error}
                      onUrdfUpload={(file) => { urdfUploadMutation.mutate(file); }}
                      onConfigSave={(config) => { filterConfigMutation.mutate(config); }}
                      configSaving={filterConfigMutation.isPending}
                    />
                  </div>
                ) : recordingUrl ? (
                  <RerunViewer recordingUrl={recordingUrl} />
                ) : replayReady && selected !== null ? (
                  <div className="viewer-placeholder">
                    <div className="signal-preview">
                      <i /><i /><i /><i /><i /><i /><i /><i />
                    </div>
                    <h3>{copy.viewer.placeholderTitle}</h3>
                    <p>{copy.viewer.placeholderBody}</p>
                  </div>
                ) : (
                  <div className="viewer-placeholder">
                    <div className="signal-preview">
                      <i /><i /><i /><i /><i /><i /><i /><i />
                    </div>
                    <h3>{copy.viewer.placeholderTitle}</h3>
                    <p>{copy.viewer.placeholderBody}</p>
                  </div>
                )}
              </div>

              {selectedEpisode && (
                <footer className="episode-detail">
                  <div><span>{copy.viewer.length}</span><strong>{selectedEpisode.length} {copy.viewer.frames}</strong></div>
                  <div><span>{copy.viewer.duration}</span><strong>{selectedEpisode.duration_seconds.toFixed(1)} s</strong></div>
                  <div className="task">
                    <span>{copy.viewer.task}</span>
                    <strong>{selectedEpisode.tasks[0]}</strong>
                    {(selectedEpisode.subtasks?.length ?? 0) > 0 && (
                      <div className="subtask-list">
                        <span>{copy.viewer.subtasks}</span>
                        {selectedEpisode.subtasks?.map((subtask, index) => (
                          <div className="subtask-row" key={`${subtask.start_frame}-${subtask.end_frame}-${index}`}>
                            <small>{subtaskTimeRange(subtask.start_seconds, subtask.end_seconds)}</small>
                            {subtask.skill && <em>{subtask.skill}</em>}
                            <b>{subtask.prompt}</b>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                </footer>
              )}
              {exportedResult && (
                <div className="success">
                  {copy.viewer.exportedPrefix} {exportedResult.episode_count} {copy.viewer.episodeCountSuffix} {exportedResult.output_path}
                  <br />
                  {copy.viewer.report}: {exportedResult.report_path}
                </div>
              )}
            </section>

            {!showCleaningReport && (
              <>
                <div
                  aria-label={copy.quality.resizePanel}
                  aria-orientation="vertical"
                  aria-valuemax={maxQualityPanelWidth}
                  aria-valuemin={minQualityPanelWidth}
                  aria-valuenow={qualityPanelWidth}
                  className="quality-resizer"
                  role="separator"
                  tabIndex={0}
                  onPointerDown={resizeQualityPanel}
                />

                <QualityReport
                  copy={copy}
                  quality={selectedQuality}
                  filterDetail={activeFilterStage ? selectedFilterDetail : null}
                  filterPending={filterDetailQuery.isLoading || urdfUploadMutation.isPending || filterConfigMutation.isPending}
                  pending={decisionMutation.isPending || cleaningMutation.isPending}
                  rerunPending={cleaningMutation.isPending && cleaningRunScope === "selected"}
                  requiresRerun={Boolean(cleaningSummary?.requires_rerun)}
                  archiveStatus={
                    selected === null ? null : archiveByEpisode.get(selected) ?? null
                  }
                  archivePending={archiveMutation.isPending}
                  archiveDisabled={!archiveMission}
                  onArchiveEpisode={() => {
                    // force: 手点就是要重传, 不跟幂等判据商量。
                    if (selected !== null) {
                      archiveMutation.mutate({ episodeIndexes: [selected], force: true });
                    }
                  }}
                  onReview={(action) => {
                    if (selected !== null) decisionMutation.mutate({ episodeIndex: selected, action });
                  }}
                  onAddToPipeline={() => {
                    if (selected !== null) cleaningMutation.mutate([selected]);
                  }}
                  onOpenFilter={(stageId) => {
                    setActiveFilterStage(stageId);
                    setRecordingUrl(null);
                    setExportedResult(null);
                  }}
                />
              </>
            )}
          </section>
        </>
      ) : (
        <section className="empty-state">
          <div className="empty-icon">↳</div>
          <h2>{copy.import.emptyTitle}</h2>
          <p>{copy.import.emptyBody}</p>
        </section>
        ))}
    </main>
  );
}

function ExportPanel({
  copy,
  formats,
  selectedFormat,
  outputDir,
  scope,
  exportCount,
  checkedCount,
  cleaningReady,
  pending,
  disabled,
  onFormatChange,
  onOutputDirChange,
  onScopeChange,
  onExport,
  montagePending,
  montageDisabled,
  montageUrl,
  onMontage,
}: {
  copy: Translation;
  formats: FormatInfo[];
  selectedFormat: string;
  outputDir: string;
  scope: ExportScope;
  exportCount: number;
  checkedCount: number;
  cleaningReady: boolean;
  pending: boolean;
  disabled: boolean;
  onFormatChange: (value: string) => void;
  onOutputDirChange: (value: string) => void;
  onScopeChange: (value: ExportScope) => void;
  onExport: () => void;
  montagePending: boolean;
  montageDisabled: boolean;
  montageUrl: string | null;
  onMontage: () => void;
}) {
  return (
    <div className="export-panel">
      <label>
        <span>{copy.exportPanel.format}</span>
        <select
          aria-label={copy.exportPanel.format}
          value={selectedFormat}
          onChange={(event) => { onFormatChange(event.target.value); }}
        >
          {formats.map((format) => (
            <option key={format.id} value={format.id}>
              {format.label}
            </option>
          ))}
        </select>
      </label>
      <label className="export-output">
        <span>{copy.exportPanel.outputFolder}</span>
        <input
          aria-label={copy.exportPanel.outputFolder}
          value={outputDir}
          placeholder={copy.exportPanel.outputPlaceholder}
          onChange={(event) => { onOutputDirChange(event.target.value); }}
        />
      </label>
      <label>
        <span>{copy.exportPanel.scope}</span>
        <select
          aria-label={copy.exportPanel.scope}
          value={scope}
          onChange={(event) => { onScopeChange(event.target.value as ExportScope); }}
        >
          <option value="selected">{copy.exportPanel.selectedEpisode}</option>
          <option value="all">{copy.exportPanel.allEpisodes}</option>
          <option value="filtered">{copy.exportPanel.filteredEpisodes}</option>
          <option value="checked">{copy.exportPanel.checkedEpisodes}</option>
          <option value="status_passed" disabled={!cleaningReady}>{copy.exportPanel.passedEpisodes}</option>
          <option value="status_review" disabled={!cleaningReady}>{copy.exportPanel.reviewEpisodes}</option>
          <option value="status_excluded" disabled={!cleaningReady}>{copy.exportPanel.excludedEpisodes}</option>
        </select>
      </label>
      <div className="export-count" aria-live="polite">
        <span>{copy.exportPanel.exportingCount}</span>
        <strong>{exportCount}</strong>
        <small>{copy.exportPanel.scopeCount(exportCount, checkedCount)}</small>
      </div>
      <button type="button" disabled={disabled} onClick={onExport}>
        {pending ? copy.viewer.exporting : copy.exportPanel.exportCount(exportCount)}
      </button>
      <div className="export-montage">
        <button type="button" className="secondary" disabled={montageDisabled} onClick={onMontage}>
          {montagePending ? copy.exportPanel.montagePending : copy.exportPanel.montage}
        </button>
        <small>{copy.exportPanel.montageHint}</small>
      </div>
      {/* 预览紧贴生成它的那个按钮, 不甩到面板外面去; 独占一行是因为要横跨整个面板才放得下。 */}
      {montageUrl && (
        <div className="montage-preview">
          <span>{copy.exportPanel.montageReady}</span>
          {/* 签名 URL 里已经带了 exp/sig，<video> 直接放得动；下载链接同理。 */}
          <video
            aria-label={copy.exportPanel.montageReady}
            src={montageUrl}
            controls
            preload="metadata"
          />
          <a href={montageUrl} download>
            {copy.exportPanel.montageDownload}
          </a>
        </div>
      )}
    </div>
  );
}

/**
 * 归档面板: 选任务 + 把勾选的集送进主站数据表。
 * 刻意复用 exportPanel 的勾选态 (checkedEpisodeIndexes) —— 再养一套「归档选择」只会让人
 * 分不清自己到底选了哪些。
 */
function ArchivePanel({
  copy,
  missions,
  missionsPending,
  missionsError,
  missionUuid,
  pending,
  state,
  run,
  error,
  checkedCount,
  onMissionChange,
  onArchive,
}: {
  copy: Translation;
  missions: MissionOption[];
  missionsPending: boolean;
  missionsError: unknown;
  missionUuid: string | null;
  pending: boolean;
  state: ArchiveState | null;
  run: ArchiveItem[] | null;
  error: unknown;
  checkedCount: number;
  onMissionChange: (missionUuid: string) => void;
  onArchive: () => void;
}) {
  const missionsMessage = errorMessage(missionsError);
  const archiveMessage = errorMessage(error);
  const failed = run?.filter((item) => item.status === "failed") ?? [];
  return (
    <div className="archive-panel">
      <label>
        <span>{copy.archive.mission}</span>
        <select
          aria-label={copy.archive.mission}
          value={missionUuid ?? ""}
          disabled={missionsPending || missions.length === 0}
          onChange={(event) => { onMissionChange(event.target.value); }}
        >
          <option value="">
            {missionsPending ? copy.archive.loadingMissions : copy.archive.chooseMission}
          </option>
          {missions.map((mission) => (
            <option key={mission.uuid} value={mission.uuid}>
              {mission.name || mission.uuid}
            </option>
          ))}
        </select>
      </label>
      <button
        type="button"
        disabled={pending || !missionUuid || checkedCount === 0}
        onClick={onArchive}
      >
        {pending ? copy.archive.archiving : copy.archive.archiveChecked(checkedCount)}
      </button>
      <div className="archive-status" aria-live="polite">
        <span>{copy.archive.hint}</span>
        {state?.summary && (
          <small>
            {copy.archive.summary(state.summary.passed, state.summary.archived, state.summary.failed)}
          </small>
        )}
        {run && (
          <small>
            {copy.archive.lastRun(
              run.filter((item) => item.status === "archived").length,
              failed.length,
              run.filter((item) => item.status === "skipped").length,
            )}
          </small>
        )}
      </div>
      {failed.length > 0 && (
        // 逐项失败要让人看见原因, 否则「N 个失败」等于没说。
        <ul className="archive-errors">
          {failed.map((item) => (
            <li key={item.episode_index}>
              {episodeLabel(item.episode_index)}: {item.error}
            </li>
          ))}
        </ul>
      )}
      {missionsMessage && <p className="error">{missionsMessage}</p>}
      {archiveMessage && <p className="error">{archiveMessage}</p>}
    </div>
  );
}

function OperationError({ error }: { error: unknown }) {
  const message = errorMessage(error);
  if (!message) return null;
  return (
    <p className="operation-error" role="alert">
      {message}
    </p>
  );
}

type FeatureSchema = Record<string, unknown>;

function asRecord(value: unknown): FeatureSchema | null {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    ? value as FeatureSchema
    : null;
}

function featureSchema(project: Project, key: string): FeatureSchema | null {
  return asRecord(project.dataset.features[key]);
}

function firstSchemaString(schema: FeatureSchema | null, keys: string[]) {
  for (const key of keys) {
    const value = schema?.[key];
    if (typeof value === "string" && value.trim()) return value.trim();
  }
  return null;
}

function schemaShape(schema: FeatureSchema | null) {
  const shape = schema?.shape;
  return Array.isArray(shape) && shape.every((value) => typeof value === "number")
    ? `[${shape.join(", ")}]`
    : null;
}

function schemaLabel(schema: FeatureSchema | null, fallback: string) {
  const shape = schemaShape(schema);
  const dtype = typeof schema?.dtype === "string" ? schema.dtype : null;
  if (!shape && !dtype) return fallback;
  return [shape, dtype].filter(Boolean).join(" · ");
}

function inferActionRepresentation(schema: FeatureSchema | null, fallback: string) {
  const declared = firstSchemaString(schema, [
    "representation",
    "action_representation",
    "action_type",
    "control_mode",
  ]);
  if (declared) return declared;
  const names = asRecord(schema?.names);
  const motors = names?.motors;
  if (Array.isArray(motors) && motors.some((name) => typeof name === "string" && name.trim())) {
    return "Joint action";
  }
  const flatNames = Array.isArray(schema?.names) ? schema.names : [];
  if (flatNames.some((name) => typeof name === "string" && /eef|end.?effector/i.test(name))) {
    return "EEF action · mode not declared";
  }
  return fallback;
}

function average(values: (number | null | undefined)[]) {
  const finite = values.filter((value): value is number => typeof value === "number" && Number.isFinite(value));
  return finite.length > 0 ? finite.reduce((total, value) => total + value, 0) / finite.length : null;
}

function formatDuration(totalSeconds: number) {
  const seconds = Math.max(0, Math.round(totalSeconds));
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  const remainder = seconds % 60;
  if (hours > 0) return `${hours}h ${minutes}m ${remainder}s`;
  if (minutes > 0) return `${minutes}m ${remainder}s`;
  return `${remainder}s`;
}

function datasetName(path: string) {
  return path.replace(/[\\/]+$/, "").split(/[\\/]/).pop() || path;
}

function humanizeMetric(metric: string) {
  const labels: Record<string, string> = {
    visual_clarity: "Visual clarity",
    smoothness: "Smoothness",
    path_efficiency: "Path efficiency",
    runtime: "Runtime",
    actuator_saturation: "Actuator saturation",
    sudden_change: "Sudden change",
    state_action_alignment: "State-action alignment",
    extreme_value: "Extreme value",
    metadata_completeness: "Metadata completeness",
  };
  return labels[metric] ?? metric.replaceAll("_", " ").replace(/^\w/, (value) => value.toUpperCase());
}

function reportQualityMetrics(summary: CleaningSummary) {
  const values = new Map<string, number[]>();
  for (const result of summary.results) {
    for (const [metric, score] of Object.entries(result.per_attribute_scores)) {
      if (!Number.isFinite(score)) continue;
      values.set(metric, [...(values.get(metric) ?? []), score]);
    }
  }
  return [...values.entries()]
    .map(([metric, scores]) => ({
      metric,
      label: humanizeMetric(metric),
      score: Math.round((average(scores) ?? 0) * 100),
    }))
    .sort((left, right) => left.metric.localeCompare(right.metric));
}

function downloadCleaningReport(
  project: Project,
  episodes: Episode[],
  summary: CleaningSummary,
  filterSummary: FilterSummary | null,
  signals: ReportSignals | null,
  signalsError: unknown,
) {
  const payload = {
    generated_at: new Date().toISOString(),
    dataset: project.dataset,
    episode_statistics: {
      count: episodes.length,
      duration_seconds: episodes.reduce((total, episode) => total + episode.duration_seconds, 0),
      tasks: [...new Set(episodes.flatMap((episode) => episode.tasks).filter(Boolean))],
    },
    cleaning: summary,
    filters: filterSummary,
    signals: signals ?? {
      available: false,
      error: errorMessage(signalsError) ?? "signals unavailable",
    },
  };
  const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = `${datasetName(project.dataset.path)}-cleaning-report.json`;
  anchor.click();
  URL.revokeObjectURL(url);
}

function CleaningReportDashboard({
  copy,
  project,
  episodes,
  summary,
  filterSummary,
  reportEpisodeIndex,
  reportSignals,
  reportSignalsPending,
  reportSignalsError,
  exportPending,
  exportError,
  exportedResult,
  onInspect,
  onReportEpisodeChange,
  onSelect,
  onDownload,
  onExportClean,
}: {
  copy: Translation;
  project: Project;
  episodes: Episode[];
  summary: CleaningSummary;
  filterSummary: FilterSummary | null;
  reportEpisodeIndex: number | null;
  reportSignals: ReportSignals | null;
  reportSignalsPending: boolean;
  reportSignalsError: unknown;
  exportPending: boolean;
  exportError: unknown;
  exportedResult: ExportResult | null;
  onInspect: () => void;
  onReportEpisodeChange: (episodeIndex: number) => void;
  onSelect: (episodeIndex: number) => void;
  onDownload: () => void;
  onExportClean: () => void;
}) {
  const notDeclared = copy.report.notDeclared;
  const action = featureSchema(project, "action");
  const observation = featureSchema(project, "observation.state");
  const timestamp = featureSchema(project, "timestamp");
  const totalDuration = episodes.reduce((total, episode) => total + episode.duration_seconds, 0);
  const scoredAverage = average(summary.results.map((result) => result.score));
  const overallScore = scoredAverage === null ? null : Math.round(scoredAverage * 100);
  const sortedResults = [...summary.results].sort((left, right) => {
    if (left.score === null) return right.score === null ? left.episode_index - right.episode_index : 1;
    if (right.score === null) return -1;
    return left.score - right.score || left.episode_index - right.episode_index;
  });
  const statuses: { status: CleaningStatus; count: number }[] = [
    { status: "passed", count: summary.passed_count },
    { status: "excluded", count: summary.excluded_count },
    { status: "review", count: summary.review_count },
  ];
  const tasks = [...new Set(episodes.flatMap((episode) => episode.tasks).filter(Boolean))];
  const durations = episodes.map((episode) => episode.duration_seconds).sort((left, right) => left - right);
  const medianDuration = durations.length > 0
    ? durations[Math.floor((durations.length - 1) / 2)]
    : 0;
  const cameraFeatures = project.dataset.video_keys
    .map((key) => ({ key, schema: featureSchema(project, key) }))
    .filter(({ schema }) => schema !== null);
  const firstCameraShape = schemaShape(cameraFeatures[0]?.schema ?? null);
  const cameraSummary = cameraFeatures.length > 0
    ? `${cameraFeatures.length} RGB${firstCameraShape ? ` · ${firstCameraShape.replaceAll(/[\[\],]/g, " ").trim().replaceAll(/\s+/g, " × ")}` : ""}`
    : "0";
  const translation = firstSchemaString(action, ["translation", "translation_order", "position_order"]);
  const rotation = firstSchemaString(action, ["rotation", "rotation_representation"]);
  const quaternionOrder = firstSchemaString(action, ["quaternion_order", "quaternion_convention"]);
  const coordinateFrame = firstSchemaString(action, ["coordinate_frame", "frame"]);
  const timestampUnit = firstSchemaString(timestamp, ["unit", "units"]);
  const metrics = reportQualityMetrics(summary);
  const visualMetrics = metrics.filter(({ metric }) =>
    /visual|clarity|time|sync|metadata|runtime/i.test(metric),
  ).slice(0, 3);
  const motionMetrics = metrics.filter(({ metric }) =>
    !visualMetrics.some((visual) => visual.metric === metric),
  ).slice(0, 3);
  const recommendations = [
    summary.review_count > 0 ? copy.report.reviewEpisodes(summary.review_count) : null,
    summary.excluded_count > 0 ? copy.report.excludeEpisodes(summary.excluded_count) : null,
    !coordinateFrame || !quaternionOrder ? copy.report.declareSemantics : null,
  ].filter(Boolean);

  const contractRows = [
    [copy.report.actionRepresentation, inferActionRepresentation(action, notDeclared)],
    [copy.report.actionShape, schemaLabel(action, notDeclared)],
    [copy.report.translation, translation ?? notDeclared],
    [copy.report.rotation, rotation ?? notDeclared],
    [copy.report.quaternionOrder, quaternionOrder ?? notDeclared],
    [copy.report.coordinateFrame, coordinateFrame ?? notDeclared],
    [copy.report.observationState, schemaLabel(observation, notDeclared)],
    [
      copy.report.timestamp,
      timestamp ? `${schemaLabel(timestamp, notDeclared)}${timestampUnit ? ` · ${timestampUnit}` : ""}` : notDeclared,
    ],
  ];

  return (
    <section className="cleaning-report-dashboard">
      <header className="report-page-header">
        <div>
          <div className="report-title-line">
            <h2>{copy.report.title}</h2>
            <strong>{datasetName(project.dataset.path)}</strong>
            <span>{copy.report.pipelineComplete}</span>
          </div>
          <p>{copy.report.analyzed(summary.total)} · {project.dataset.format} {project.dataset.version}</p>
        </div>
        <div className="report-page-actions">
          <button type="button" className="secondary" onClick={onInspect}>{copy.report.inspectEpisodes}</button>
          <button type="button" className="secondary" onClick={onDownload}>{copy.report.exportReport}</button>
          <button type="button" disabled={exportPending || summary.passed_count === 0} onClick={onExportClean}>
            {exportPending ? copy.viewer.exporting : copy.report.exportCleanDataset}
          </button>
        </div>
      </header>

      {exportedResult && (
        <p className="report-export-success">
          {copy.viewer.exportedPrefix} {exportedResult.episode_count} {copy.viewer.episodeCountSuffix} {exportedResult.output_path}
        </p>
      )}
      <OperationError error={exportError} />

      <div className="report-snapshot">
        <ReportMetric label={copy.report.episodes} value={project.dataset.total_episodes.toLocaleString()} />
        <ReportMetric label={copy.report.frames} value={project.dataset.total_frames.toLocaleString()} />
        <ReportMetric label={copy.report.duration} value={formatDuration(totalDuration)} />
        <ReportMetric label={copy.report.rate} value={`${project.dataset.fps} Hz`} />
        <ReportMetric label={copy.report.sourceFormat} value={`${project.dataset.format} · ${project.dataset.version}`} />
        <ReportMetric
          label={copy.report.overallScore}
          value={overallScore === null ? copy.quality.notScored : `${overallScore} / 100`}
          accent={overallScore !== null}
        />
      </div>

      <section className="report-card report-distribution">
        <div className="report-section-heading">
          <div>
            <h3>{copy.report.qualityDistribution}</h3>
            <p>{copy.report.scoreHint}</p>
          </div>
          <div className="report-legend">
            {statuses.map(({ status, count }) => (
              <span className={status} key={status}>{statusLabel(status, copy)} <b>{count}</b></span>
            ))}
          </div>
        </div>
        <div className="report-score-chart">
          <div aria-hidden="true" className="score-axis">
            <span>100</span><span>75</span><span>50</span><span>25</span><span>0</span>
          </div>
          <div className="score-bars" role="list" aria-label={copy.cleaningSummary.scoreChart}>
            {sortedResults.map((result) => {
              const score = result.score ?? 0;
              return (
                <button
                  aria-label={`${episodeLabel(result.episode_index)} score ${Math.round(score * 100)} status ${statusLabel(result.status, copy)}`}
                  className={`score-bar ${result.status}`}
                  key={result.episode_index}
                  onClick={() => { onSelect(result.episode_index); }}
                  style={{ "--bar-height": `${Math.max(5, Math.round(score * 100))}%` } as CSSProperties}
                  type="button"
                >
                  <i />
                </button>
              );
            })}
          </div>
        </div>
        <div className="report-status-strip">
          {statuses.map(({ status, count }) => {
            const results = summary.results
              .filter((result) => result.status === status)
              .sort((left, right) => left.episode_index - right.episode_index);
            const visible = results.slice(0, 6);
            return (
              <div className={`report-status-group ${status}`} key={status}>
                <strong>{statusLabel(status, copy).toUpperCase()} {count}</strong>
                <span>
                  {visible.map((result) => (
                    <button
                      key={result.episode_index}
                      type="button"
                      aria-label={`${compactEpisodeLabel(result.episode_index)} ${statusLabel(status, copy)}`}
                      onClick={() => { onSelect(result.episode_index); }}
                    >
                      {compactEpisodeLabel(result.episode_index)}
                    </button>
                  ))}
                  {results.length > visible.length && <small>+{results.length - visible.length}</small>}
                  {results.length === 0 && <small>—</small>}
                </span>
              </div>
            );
          })}
        </div>
      </section>

      <ReportSignalCharts
        copy={copy}
        episodes={episodes}
        selectedEpisodeIndex={reportEpisodeIndex}
        signals={reportSignals}
        pending={reportSignalsPending}
        error={reportSignalsError}
        onEpisodeChange={onReportEpisodeChange}
      />

      <div className="report-detail-grid">
        <section className="report-card">
          <h3>{copy.report.dataContract}</h3>
          <dl className="report-definition-list">
            {contractRows.map(([label, value]) => (
              <div key={label}>
                <dt>{label}</dt>
                <dd>{value}</dd>
              </div>
            ))}
          </dl>
        </section>

        <section className="report-card">
          <h3>{copy.report.taskAndSensors}</h3>
          <span className="report-overline">{copy.report.taskDescription}</span>
          <p className="report-task">{tasks[0] ?? copy.report.noTask}</p>
          {tasks.length > 1 && <small className="report-more-tasks">+{tasks.length - 1} more task descriptions</small>}
          <dl className="report-definition-list">
            <div><dt>{copy.report.robot}</dt><dd>{project.dataset.robot_type || notDeclared}</dd></div>
            <div><dt>{copy.report.cameras}</dt><dd>{cameraSummary}</dd></div>
            <div title={project.dataset.video_keys.join(", ")}>
              <dt>{copy.report.streams}</dt>
              <dd>{project.dataset.video_keys.length > 0 ? project.dataset.video_keys.join(", ") : notDeclared}</dd>
            </div>
            <div>
              <dt>{copy.report.episodeLength}</dt>
              <dd>
                {durations.length > 0
                  ? `${medianDuration.toFixed(1)}s median · ${durations[0].toFixed(1)}–${durations.at(-1).toFixed(1)}s range`
                  : notDeclared}
              </dd>
            </div>
          </dl>
        </section>
      </div>

      <section className="report-card report-findings">
        <h3>{copy.report.qualityFindings}</h3>
        <div className="report-findings-grid">
          <ReportMetricGroup title={copy.report.visualTemporal} metrics={visualMetrics} />
          <ReportMetricGroup title={copy.report.motionControl} metrics={motionMetrics} />
          <div className="report-recommendations">
            <h4>{copy.report.recommendedActions}</h4>
            {(recommendations.length > 0 ? recommendations : [copy.report.noActions]).map((recommendation, index) => (
              <p key={recommendation}>
                <span className={index === 1 ? "danger" : index === 0 ? "warning" : ""} aria-hidden="true">•</span>
                {recommendation}
              </p>
            ))}
          </div>
        </div>
        <footer>
          Report schema v1.0 · {filterSummary?.stages.length ?? 0} checks · {summary.scorer_version} · local
        </footer>
      </section>
    </section>
  );
}

const reportChartColors = ["#62aaf3", "#ef7f8c", "#75d7a4", "#f0bf68"];
const reportChartWidth = 640;
const reportChartHeight = 250;
const reportChartPlot = { left: 48, top: 18, right: 624, bottom: 214 };

function ReportSignalCharts({
  copy,
  episodes,
  selectedEpisodeIndex,
  signals,
  pending,
  error,
  onEpisodeChange,
}: {
  copy: Translation;
  episodes: Episode[];
  selectedEpisodeIndex: number | null;
  signals: ReportSignals | null;
  pending: boolean;
  error: unknown;
  onEpisodeChange: (episodeIndex: number) => void;
}) {
  const unavailable = {
    no_named_gripper_dimensions: copy.report.noNamedGripperDimensions,
    no_gripper_samples: copy.report.noGripperSamples,
  }[signals?.gripper_unavailable_reason ?? ""];
  const episodeSelect = (
    <label className="report-signal-controls">
      <span>{copy.report.reportEpisode}</span>
      <select
        aria-label={copy.report.reportEpisode}
        disabled={episodes.length === 0}
        value={selectedEpisodeIndex ?? ""}
        onChange={(event) => { onEpisodeChange(Number(event.target.value)); }}
      >
        {[...episodes]
          .sort((left, right) => left.episode_index - right.episode_index)
          .map((episode) => (
            <option key={episode.episode_index} value={episode.episode_index}>
              {episodeLabel(episode.episode_index)}
            </option>
          ))}
      </select>
    </label>
  );
  return (
    <section className="report-card report-signals">
      <div className="report-section-heading">
        <div>
          <h3>{copy.report.datasetSignals}</h3>
          <p>{copy.report.timeSeconds} · {copy.report.durationSeconds}</p>
        </div>
      </div>
      <div className="report-signal-grid">
        <div className="report-signal-panel">
          <div className="report-signal-chart-header">
            <h4>{copy.report.gripperCurve}</h4>
            {episodeSelect}
          </div>
          {pending && !signals ? (
            <div className="report-chart-empty">{copy.report.loadingSignals}</div>
          ) : error && !signals ? (
            <div className="report-chart-empty error">{copy.report.signalsError}</div>
          ) : signals ? (
            signals.gripper_series.length > 0 ? (
              <GripperCurveChart copy={copy} series={signals.gripper_series} />
            ) : (
              <div className="report-chart-empty">
                {unavailable ?? copy.report.noGripperSamples}
              </div>
            )
          ) : null}
        </div>
        <div className="report-signal-panel">
          <h4>{copy.report.durationDistribution}</h4>
          {pending && !signals ? (
            <div className="report-chart-empty">{copy.report.loadingSignals}</div>
          ) : error && !signals ? (
            <div className="report-chart-empty error">{copy.report.signalsError}</div>
          ) : signals ? (
            <EpisodeDurationChart copy={copy} signals={signals} />
          ) : null}
        </div>
      </div>
    </section>
  );
}

function GripperCurveChart({
  copy,
  series,
}: {
  copy: Translation;
  series: ReportGripperSeries[];
}) {
  const points = series.flatMap((item) => item.points);
  const [minX, maxX] = chartExtent(points.map((point) => point.timestamp), false);
  const [minY, maxY] = chartExtent(points.map((point) => point.value), true);
  const xTicks = chartTicks(minX, maxX);
  const yTicks = chartTicks(minY, maxY);
  return (
    <>
      <svg
        aria-label={copy.report.gripperCurve}
        className="report-chart"
        role="img"
        viewBox={`0 0 ${reportChartWidth} ${reportChartHeight}`}
      >
        <title>{copy.report.gripperCurve}</title>
        <desc>{`${series.length} gripper action series over ${maxX.toFixed(2)} seconds`}</desc>
        <ChartGrid
          xTicks={xTicks}
          yTicks={yTicks}
          minX={minX}
          maxX={maxX}
          minY={minY}
          maxY={maxY}
        />
        {series.map((item, index) => (
          <path
            d={chartLinePath(item, minX, maxX, minY, maxY)}
            fill="none"
            key={`${item.dimension_index}-${item.label}`}
            stroke={reportChartColors[index % reportChartColors.length]}
            strokeLinecap="round"
            strokeLinejoin="round"
            strokeWidth="2.4"
            vectorEffect="non-scaling-stroke"
          />
        ))}
        <text className="report-chart-axis-label" x="336" y="246">{copy.report.timeSeconds}</text>
        <text className="report-chart-axis-label" transform="rotate(-90 12 116)" x="12" y="116">
          {copy.report.actionValue}
        </text>
      </svg>
      <div className="report-chart-legend">
        {series.map((item, index) => (
          <span key={`${item.dimension_index}-${item.label}`}>
            <i style={{ background: reportChartColors[index % reportChartColors.length] }} />
            {item.label}
          </span>
        ))}
      </div>
    </>
  );
}

function EpisodeDurationChart({
  copy,
  signals,
}: {
  copy: Translation;
  signals: ReportSignals;
}) {
  const rows = signals.episode_durations;
  const maxDuration = Math.max(
    signals.mean_episode_duration_seconds,
    ...rows.map((row) => row.duration_seconds),
    1,
  );
  const yTicks = chartTicks(0, maxDuration);
  const plotWidth = reportChartPlot.right - reportChartPlot.left;
  const slot = plotWidth / Math.max(rows.length, 1);
  const barWidth = Math.max(1, Math.min(18, slot * 0.72));
  const meanY = chartScaleY(signals.mean_episode_duration_seconds, 0, maxDuration);
  const labelEvery = Math.max(1, Math.ceil(rows.length / 8));
  return (
    <>
      <svg
        aria-label={copy.report.durationDistribution}
        className="report-chart"
        role="img"
        viewBox={`0 0 ${reportChartWidth} ${reportChartHeight}`}
      >
        <title>{copy.report.durationDistribution}</title>
        <desc>{`${rows.length} episodes; ${copy.report.meanDuration(signals.mean_episode_duration_seconds)}`}</desc>
        {yTicks.map((tick) => {
          const y = chartScaleY(tick, 0, maxDuration);
          return (
            <g key={tick}>
              <line className="report-chart-gridline" x1={reportChartPlot.left} x2={reportChartPlot.right} y1={y} y2={y} />
              <text className="report-chart-tick" textAnchor="end" x={reportChartPlot.left - 7} y={y + 4}>{tick.toFixed(1)}</text>
            </g>
          );
        })}
        {rows.map((row, index) => {
          const x = reportChartPlot.left + slot * index + (slot - barWidth) / 2;
          const y = chartScaleY(row.duration_seconds, 0, maxDuration);
          return (
            <g key={row.episode_index}>
              <rect
                fill="#4e9ff3"
                height={Math.max(1, reportChartPlot.bottom - y)}
                rx="2"
                width={barWidth}
                x={x}
                y={y}
              />
              {(index % labelEvery === 0 || index === rows.length - 1) && (
                <text className="report-chart-tick" textAnchor="middle" x={x + barWidth / 2} y={reportChartPlot.bottom + 16}>
                  {row.episode_index}
                </text>
              )}
            </g>
          );
        })}
        <line
          className="report-chart-mean"
          x1={reportChartPlot.left}
          x2={reportChartPlot.right}
          y1={meanY}
          y2={meanY}
        />
        <text className="report-chart-mean-label" textAnchor="end" x={reportChartPlot.right} y={Math.max(12, meanY - 7)}>
          {copy.report.meanDuration(signals.mean_episode_duration_seconds)}
        </text>
        <text className="report-chart-axis-label" x="336" y="246">{copy.report.episodeIndex}</text>
        <text className="report-chart-axis-label" transform="rotate(-90 12 116)" x="12" y="116">
          {copy.report.durationSeconds}
        </text>
      </svg>
      <p className="report-chart-summary">
        {rows.length} {copy.report.episodes.toLowerCase()} · {copy.report.meanDuration(signals.mean_episode_duration_seconds)}
      </p>
    </>
  );
}

function ChartGrid({
  xTicks,
  yTicks,
  minX,
  maxX,
  minY,
  maxY,
}: {
  xTicks: number[];
  yTicks: number[];
  minX: number;
  maxX: number;
  minY: number;
  maxY: number;
}) {
  return (
    <>
      {yTicks.map((tick) => {
        const y = chartScaleY(tick, minY, maxY);
        return (
          <g key={`y-${tick}`}>
            <line className="report-chart-gridline" x1={reportChartPlot.left} x2={reportChartPlot.right} y1={y} y2={y} />
            <text className="report-chart-tick" textAnchor="end" x={reportChartPlot.left - 7} y={y + 4}>{tick.toFixed(2)}</text>
          </g>
        );
      })}
      {xTicks.map((tick) => {
        const x = chartScaleX(tick, minX, maxX);
        return (
          <text className="report-chart-tick" key={`x-${tick}`} textAnchor="middle" x={x} y={reportChartPlot.bottom + 16}>
            {tick.toFixed(1)}
          </text>
        );
      })}
    </>
  );
}

function chartExtent(values: number[], padded: boolean): [number, number] {
  const finite = values.filter(Number.isFinite);
  if (finite.length === 0) return [0, 1];
  const lower = Math.min(...finite);
  const upper = Math.max(...finite);
  if (lower === upper) {
    const padding = Math.max(1, Math.abs(lower) * 0.1);
    return [lower - padding, upper + padding];
  }
  const padding = padded ? (upper - lower) * 0.08 : 0;
  return [lower - padding, upper + padding];
}

function chartTicks(minimum: number, maximum: number) {
  return Array.from({ length: 5 }, (_, index) => minimum + ((maximum - minimum) * index) / 4);
}

function chartScaleX(value: number, minimum: number, maximum: number) {
  return reportChartPlot.left
    + ((value - minimum) / Math.max(maximum - minimum, Number.EPSILON))
    * (reportChartPlot.right - reportChartPlot.left);
}

function chartScaleY(value: number, minimum: number, maximum: number) {
  return reportChartPlot.bottom
    - ((value - minimum) / Math.max(maximum - minimum, Number.EPSILON))
    * (reportChartPlot.bottom - reportChartPlot.top);
}

function chartLinePath(
  series: ReportGripperSeries,
  minX: number,
  maxX: number,
  minY: number,
  maxY: number,
) {
  return series.points
    .map((point, index) => {
      const x = chartScaleX(point.timestamp, minX, maxX);
      const y = chartScaleY(point.value, minY, maxY);
      return `${index === 0 ? "M" : "L"} ${x.toFixed(2)} ${y.toFixed(2)}`;
    })
    .join(" ");
}

function ReportMetric({ label, value, accent = false }: { label: string; value: string; accent?: boolean }) {
  return (
    <div className={accent ? "accent" : ""}>
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  );
}

function ReportMetricGroup({
  title,
  metrics,
}: {
  title: string;
  metrics: { metric: string; label: string; score: number }[];
}) {
  return (
    <div className="report-metric-group">
      <h4>{title}</h4>
      {metrics.length > 0 ? metrics.map(({ metric, label, score }) => (
        <p key={metric}><span>{label}</span><strong>{score}</strong></p>
      )) : <p><span>Not evaluated</span><strong>—</strong></p>}
    </div>
  );
}

function summarizeCleaning(summary: CleaningSummary): CleaningSummary {
  return {
    ...summary,
    passed_count: summary.results.filter((result) => result.status === "passed").length,
    review_count: summary.results.filter((result) => result.status === "review").length,
    excluded_count: summary.results.filter((result) => result.status === "excluded").length,
    unscored_count: summary.results.filter((result) => result.status === "unscored").length,
  };
}

function EpisodeNavigation({
  copy,
  episodes,
  visibleEpisodes,
  qualityByEpisode,
  archiveByEpisode,
  selected,
  checkedEpisodeIndexes,
  searchQuery,
  activeFindingFilters,
  filterSummary,
  activeFilterStage,
  enabledFilterStages,
  taskSuccessEnabled,
  kinematicsConfigured,
  weights,
  onSearchChange,
  onToggleFindingFilter,
  onOpenFilter,
  onWeightChange,
  onToggleChecked,
  onToggleGroupChecked,
  onSelect,
}: {
  copy: Translation;
  episodes: Episode[];
  visibleEpisodes: Episode[];
  qualityByEpisode: Map<number, EpisodeQualityResult>;
  archiveByEpisode: Map<number, "archived" | "failed">;
  selected: number | null;
  checkedEpisodeIndexes: Set<number>;
  searchQuery: string;
  activeFindingFilters: string[];
  filterSummary: FilterSummary | null;
  activeFilterStage: FilterStageId | null;
  enabledFilterStages: FilterStageId[];
  taskSuccessEnabled: boolean;
  kinematicsConfigured: boolean;
  weights: Record<string, number>;
  onSearchChange: (value: string) => void;
  onToggleFindingFilter: (code: string) => void;
  onOpenFilter: (stageId: FilterStageId) => void;
  onWeightChange: (key: string, value: number) => void;
  onToggleChecked: (episodeIndex: number) => void;
  onToggleGroupChecked: (episodeIndexes: number[]) => void;
  onSelect: (episodeIndex: number) => void;
}) {
  const [collapsedStatusFolders, setCollapsedStatusFolders] = useState<CleaningStatus[]>([]);
  if (qualityByEpisode.size === 0) {
    return (
      <>
        <SidebarFilters
          copy={copy}
          searchQuery={searchQuery}
          activeFindingFilters={activeFindingFilters}
          filterSummary={filterSummary}
          activeFilterStage={activeFilterStage}
          enabledFilterStages={enabledFilterStages}
          taskSuccessEnabled={taskSuccessEnabled}
          kinematicsConfigured={kinematicsConfigured}
          weights={weights}
          onSearchChange={onSearchChange}
          onToggleFindingFilter={onToggleFindingFilter}
          onOpenFilter={onOpenFilter}
          onWeightChange={onWeightChange}
        />
        {visibleEpisodes.map((episode) => (
          <EpisodeRow
            key={episode.episode_index}
            episode={episode}
            copy={copy}
            quality={null}
            archiveStatus={null}
            active={episode.episode_index === selected}
            checked={checkedEpisodeIndexes.has(episode.episode_index)}
            onToggleChecked={() => { onToggleChecked(episode.episode_index); }}
            onSelect={() => { onSelect(episode.episode_index); }}
          />
        ))}
      </>
    );
  }
  const groups: { status: CleaningStatus; label: string; episodes: Episode[] }[] = [
    { status: "review", label: copy.status.review, episodes: [] },
    { status: "excluded", label: copy.status.excluded, episodes: [] },
    { status: "passed", label: copy.status.passed, episodes: [] },
  ];
  const folderEpisodes = hasOnlyDefaultSidebarFilters(activeFindingFilters)
    ? episodes.filter((episode) => episodeMatchesSearchQuery(episode, searchQuery))
    : visibleEpisodes;
  for (const episode of folderEpisodes) {
    const quality = qualityByEpisode.get(episode.episode_index);
    const group = groups.find((item) => item.status === quality?.status);
    if (group) group.episodes.push(episode);
  }
  return (
    <>
      <SidebarFilters
        copy={copy}
        searchQuery={searchQuery}
        activeFindingFilters={activeFindingFilters}
        filterSummary={filterSummary}
        activeFilterStage={activeFilterStage}
        enabledFilterStages={enabledFilterStages}
        taskSuccessEnabled={taskSuccessEnabled}
        kinematicsConfigured={kinematicsConfigured}
        weights={weights}
        onSearchChange={onSearchChange}
        onToggleFindingFilter={onToggleFindingFilter}
        onOpenFilter={onOpenFilter}
        onWeightChange={onWeightChange}
      />
      {groups.map((group) => (
        <StatusEpisodeFolder
          key={group.status}
          group={group}
          copy={copy}
          qualityByEpisode={qualityByEpisode}
          archiveByEpisode={archiveByEpisode}
          selected={selected}
          checkedEpisodeIndexes={checkedEpisodeIndexes}
          collapsed={collapsedStatusFolders.includes(group.status)}
          onToggleCollapsed={() =>
            { setCollapsedStatusFolders((current) =>
              current.includes(group.status)
                ? current.filter((status) => status !== group.status)
                : [...current, group.status],
            ); }
          }
          onToggleChecked={onToggleChecked}
          onToggleGroupChecked={onToggleGroupChecked}
          onSelect={onSelect}
        />
      ))}
    </>
  );
}

function StatusEpisodeFolder({
  group,
  copy,
  qualityByEpisode,
  archiveByEpisode,
  selected,
  checkedEpisodeIndexes,
  collapsed,
  onToggleCollapsed,
  onToggleChecked,
  onToggleGroupChecked,
  onSelect,
}: {
  group: { status: CleaningStatus; label: string; episodes: Episode[] };
  copy: Translation;
  qualityByEpisode: Map<number, EpisodeQualityResult>;
  archiveByEpisode: Map<number, "archived" | "failed">;
  selected: number | null;
  checkedEpisodeIndexes: Set<number>;
  collapsed: boolean;
  onToggleCollapsed: () => void;
  onToggleChecked: (episodeIndex: number) => void;
  onToggleGroupChecked: (episodeIndexes: number[]) => void;
  onSelect: (episodeIndex: number) => void;
}) {
  const episodeIndexes = group.episodes.map((episode) => episode.episode_index);
  const checkedCount = episodeIndexes.filter((episodeIndex) => checkedEpisodeIndexes.has(episodeIndex)).length;
  const allChecked = episodeIndexes.length > 0 && checkedCount === episodeIndexes.length;
  const partiallyChecked = checkedCount > 0 && !allChecked;
  return (
    <section className="episode-folder">
      <div className="folder-heading">
        <button
          type="button"
          className={`folder-toggle ${collapsed ? "" : "expanded"}`}
          aria-expanded={!collapsed}
          aria-label={`${collapsed ? "Expand" : "Collapse"} ${group.label} folder`}
          onClick={onToggleCollapsed}
        >
          <span aria-hidden="true">▸</span>
          <strong>{group.label}</strong>
        </button>
        <div className="folder-actions">
          <FolderSelectionCheckbox
            label={group.label}
            checked={allChecked}
            indeterminate={partiallyChecked}
            disabled={episodeIndexes.length === 0}
            onChange={() => { onToggleGroupChecked(episodeIndexes); }}
          />
          <small>{group.episodes.length}</small>
        </div>
      </div>
      {collapsed
        ? null
        : group.episodes.map((episode) => (
            <EpisodeRow
              key={episode.episode_index}
              episode={episode}
              copy={copy}
              quality={qualityByEpisode.get(episode.episode_index) ?? null}
              archiveStatus={archiveByEpisode.get(episode.episode_index) ?? null}
              active={episode.episode_index === selected}
              checked={checkedEpisodeIndexes.has(episode.episode_index)}
              onToggleChecked={() => { onToggleChecked(episode.episode_index); }}
              onSelect={() => { onSelect(episode.episode_index); }}
            />
          ))}
    </section>
  );
}

function FolderSelectionCheckbox({
  label,
  checked,
  indeterminate,
  disabled,
  onChange,
}: {
  label: string;
  checked: boolean;
  indeterminate: boolean;
  disabled: boolean;
  onChange: () => void;
}) {
  const checkboxReference = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (checkboxReference.current) {
      checkboxReference.current.indeterminate = indeterminate;
    }
  }, [indeterminate]);
  return (
    <label className="folder-check">
      <input
        ref={checkboxReference}
        type="checkbox"
        aria-label={`${checked ? "Clear all" : "Select all"} visible ${label} episodes for export`}
        checked={checked}
        disabled={disabled}
        onChange={onChange}
      />
    </label>
  );
}

function episodeMatchesFilters(
  episode: Episode,
  quality: EpisodeQualityResult | undefined,
  query: string,
  activeFilters: string[],
  filterSummary: FilterSummary | null,
) {
  if (!episodeMatchesSearchQuery(episode, query)) return false;
  if (hasOnlyDefaultSidebarFilters(activeFilters)) return true;
  if (activeFilters.length === 0 || (!quality && !filterSummary)) return true;
  return activeFilters.every((filter) => {
    if (isFilterStageId(filter)) {
      const stage = filterSummary?.episodes
        .find((item) => item.episode_index === episode.episode_index)
        ?.stage_status[filter];
      return Boolean(stage && !stage.skipped_reason && stage.count > 0);
    }
    return Boolean(quality?.findings.some((finding) => finding.code === filter));
  });
}

function episodeMatchesSearchQuery(episode: Episode, query: string) {
  const normalizedQuery = query.trim().toLowerCase();
  const text = [
    compactEpisodeLabel(episode.episode_index),
    episodeLabel(episode.episode_index),
    episode.tasks.join(" "),
    ...(episode.subtasks ?? []).flatMap((subtask) => [subtask.prompt, subtask.skill ?? ""]),
  ].join(" ").toLowerCase();
  if (normalizedQuery && !text.includes(normalizedQuery)) return false;
  return true;
}

function SidebarFilters({
  copy,
  searchQuery,
  activeFindingFilters,
  filterSummary,
  activeFilterStage,
  enabledFilterStages,
  taskSuccessEnabled,
  kinematicsConfigured,
  weights,
  onSearchChange,
  onToggleFindingFilter,
  onOpenFilter,
  onWeightChange,
}: {
  copy: Translation;
  searchQuery: string;
  activeFindingFilters: string[];
  filterSummary: FilterSummary | null;
  activeFilterStage: FilterStageId | null;
  enabledFilterStages: FilterStageId[];
  taskSuccessEnabled: boolean;
  kinematicsConfigured: boolean;
  weights: Record<string, number>;
  onSearchChange: (value: string) => void;
  onToggleFindingFilter: (code: string) => void;
  onOpenFilter: (stageId: FilterStageId) => void;
  onWeightChange: (key: string, value: number) => void;
}) {
  const counts = new Map((filterSummary?.stages ?? []).map((stage) => [stage.id, stage]));
  const [expandedWeightStage, setExpandedWeightStage] = useState<QualityRuleId | null>(null);
  return (
    <div className="sidebar-tools">
      <label className="search-box">
        <span>{copy.filters.search}</span>
        <input
          aria-label={copy.filters.search}
          value={searchQuery}
          onChange={(event) => { onSearchChange(event.target.value); }}
          placeholder="#000184"
        />
      </label>
      <div className="filter-box">
        <span>{copy.filters.filters}</span>
        {findingFilters(copy).map((filter) => (
          <label key={filter.code}>
            <input
              type="checkbox"
              checked={activeFindingFilters.includes(filter.code)}
              onChange={() => { onToggleFindingFilter(filter.code); }}
            />
            {filter.label}
          </label>
        ))}
        {dataFilters(copy).map((filter) => {
          const stage = filter.stageId ? counts.get(filter.stageId) : undefined;
          const configured =
            filter.id === "kinematic_consistency"
              ? kinematicsConfigured
              : filter.id === "orientation_alignment"
              ? false
              : filter.id === "task_success"
              ? taskSuccessEnabled
              : true;
          const checked = activeFindingFilters.includes(filter.code);
          const ruleEnabled =
            filter.id === "task_success"
              ? taskSuccessEnabled
              : filter.stageId
              ? enabledFilterStages.includes(filter.stageId)
              : false;
          const badge =
            !configured && (filter.id === "task_success" || filter.id === "kinematic_consistency" || filter.id === "orientation_alignment")
              ? copy.filters.notConfigured
              : stage?.skipped_reason
              ? copy.filters.notConfigured
              : String(stage?.count ?? 0);
          const weight = weights[filter.id] ?? 1;
          const weightEnabled = ruleEnabled && configured;
          const expanded = expandedWeightStage === filter.id;
          return (
            <div className={`filter-row ${activeFilterStage === filter.id ? "active" : ""}`} key={filter.id}>
              <div className="filter-row-main">
                <label>
                  <input
                    type="checkbox"
                    aria-label={filter.label}
                    checked={checked}
                    disabled={!configured}
                    onChange={() => { onToggleFindingFilter(filter.code); }}
                  />
                  <button
                    type="button"
                    className="filter-link"
                    disabled={!filter.stageId}
                    onClick={() => {
                      if (filter.stageId) onOpenFilter(filter.stageId);
                    }}
                  >
                    {filter.label}
                  </button>
                </label>
                <button
                  type="button"
                  className={`filter-expand-toggle ${expanded ? "expanded" : ""}`}
                  aria-label={`${expanded ? "Collapse" : "Expand"} ${filter.label} weight`}
                  aria-expanded={expanded}
                  onClick={() => { setExpandedWeightStage((current) => (current === filter.id ? null : filter.id)); }}
                >
                  <span aria-hidden="true">▸</span>
                </button>
                <small>{badge}</small>
              </div>
              {expanded ? (
                <div className="filter-weight-panel">
                  <input
                    aria-label={`${filter.label} weight`}
                    type="range"
                    min="0.25"
                    max="3"
                    step="0.25"
                    value={weight}
                    disabled={!weightEnabled}
                    onChange={(event) => { onWeightChange(filter.id, Number(event.target.value)); }}
                  />
                  <strong>{weight.toFixed(2)}x</strong>
                </div>
              ) : null}
            </div>
          );
        })}
      </div>
    </div>
  );
}

function EpisodeRow({
  copy,
  episode,
  quality,
  archiveStatus,
  active,
  checked,
  onToggleChecked,
  onSelect,
}: {
  copy: Translation;
  episode: Episode;
  quality: EpisodeQualityResult | null;
  archiveStatus: "archived" | "failed" | null;
  active: boolean;
  checked: boolean;
  onToggleChecked: () => void;
  onSelect: () => void;
}) {
  const label = episodeLabel(episode.episode_index);
  return (
    <div className={`episode-row-shell ${active ? "active" : ""}`}>
      <label className="episode-check">
        <input
          type="checkbox"
          aria-label={copy.exportPanel.toggleEpisode(label)}
          checked={checked}
          onChange={onToggleChecked}
        />
      </label>
      <button className="episode-row" onClick={onSelect}>
        <span>
          <strong>{quality ? compactEpisodeLabel(episode.episode_index) : label}</strong>
          <small>
            {quality
              ? `${scoreLabel(quality.score, copy)} · ${statusLabel(quality.status, copy)} · ${quality.findings.length} ${copy.quality.issues}`
              : `${episode.length} ${copy.viewer.frames} · ${episode.duration_seconds.toFixed(1)} s`}
          </small>
        </span>
        {/* 只给通过了的集挂归档徽标 —— 没通过的本来就归不了档, 挂个「未归档」是噪音。 */}
        {archiveStatus && (
          <em className={`archive-badge ${archiveStatus}`}>
            {archiveStatus === "archived" ? copy.archive.badgeArchived : copy.archive.badgeFailed}
          </em>
        )}
        <b>›</b>
      </button>
    </div>
  );
}

function FilterDetailView({
  copy,
  projectId,
  detail,
  pending,
  error,
  onUrdfUpload,
  onConfigSave,
  configSaving,
}: {
  copy: Translation;
  projectId: string;
  detail: FilterDetail | null;
  pending: boolean;
  error: Error | null;
  onUrdfUpload: (file: File) => void;
  onConfigSave: (config: Partial<FilterConfig>) => void;
  configSaving: boolean;
}) {
  if (pending) {
    return <div className="viewer-placeholder"><h3>{copy.filterDetail.loading}</h3></div>;
  }
  if (error) {
    return <div className="viewer-placeholder"><h3>{copy.filterDetail.unavailable}</h3><p>{error.message}</p></div>;
  }
  if (!detail) {
    return <div className="viewer-placeholder"><h3>{copy.filterDetail.select}</h3></div>;
  }
  return (
    <div className="filter-detail-page">
      <div className="filter-detail-header">
        <div>
          <span className="eyebrow">{copy.filterDetail.eyebrow}</span>
          <h3>{detail.title}</h3>
        </div>
        <span className={`filter-status ${detail.status}`}>
          {detail.status === "passed" ? copy.status.passed : detail.status === "review" ? copy.status.review : copy.status.skipped}
        </span>
      </div>
      {detail.stage_id === "kinematic_consistency" && (
        <KinematicConfigStrip
          copy={copy}
          detail={detail}
          onUrdfUpload={onUrdfUpload}
          onConfigSave={onConfigSave}
          saving={configSaving}
        />
      )}
      {detail.stage_id === "visual_quality" && detail.visual_quality ? (
        <VisualQualityPanel copy={copy} projectId={projectId} detail={detail} />
      ) : detail.stage_id === "orientation_alignment" ? (
        <OrientationPanel detail={detail} />
      ) : detail.stage_id === "metadata_completeness" ? (
        <MetadataCompletenessPanel copy={copy} detail={detail} />
      ) : (
        <>
          <SignalChart detail={detail} />
          <FilterRows copy={copy} detail={detail} />
        </>
      )}
    </div>
  );
}

function VisualQualityPanel({
  copy,
  projectId,
  detail,
}: {
  copy: Translation;
  projectId: string;
  detail: FilterDetail;
}) {
  const evidence = detail.visual_quality!;
  const [camera, setCamera] = useState("all");
  const [issue, setIssue] = useState("all");
  const [metricsOpen, setMetricsOpen] = useState(false);
  const [preview, setPreview] = useState<{ url: string; alt: string; frame: number } | null>(null);
  const [failedImages, setFailedImages] = useState<Set<string>>(() => new Set());
  const cameras = [...new Set(evidence.incidents.map((incident) => incident.camera))].sort();
  const issues = [...new Set(evidence.incidents.map((incident) => incident.issue))].sort();
  const incidents = evidence.incidents.filter(
    (incident) =>
      (camera === "all" || incident.camera === camera)
      && (issue === "all" || incident.issue === issue),
  );
  const issueRate = evidence.sampled_frame_count
    ? ((evidence.issue_sample_count / evidence.sampled_frame_count) * 100).toFixed(1)
    : "0.0";
  const summary = detail.status === "skipped"
    ? copy.filterDetail.visualSystemIssue
    : detail.status === "passed" && evidence.issue_sample_count
      ? copy.filterDetail.visualPassWithIssues(evidence.issue_sample_count)
      : detail.status === "review"
        ? copy.filterDetail.visualReviewSummary(evidence.issue_sample_count)
        : copy.filterDetail.visualClean;
  const systemIssues = detail.table_rows.filter((row) =>
    ["video_missing", "decode_failed"].includes(String(row.issue ?? "")),
  );

  return (
    <div className="visual-quality-panel">
      <section className={`visual-quality-summary ${detail.status}`}>
        <div>
          <span className="eyebrow">{copy.filterDetail.visualEvidence}</span>
          <strong>{summary}</strong>
        </div>
        <div className="visual-quality-metrics">
          <div><b>{copy.filterDetail.visualIssueIntervals(evidence.incidents.length)}</b><small>{copy.filterDetail.visualTimeline}</small></div>
          <div><b>{copy.filterDetail.visualAffectedCameras(evidence.affected_camera_count, evidence.camera_count)}</b><small>{copy.filterDetail.visualCamera}</small></div>
          <div><b>{copy.filterDetail.visualSampledFrames(evidence.sampled_frame_count)}</b><small>{evidence.episode_frame_count} total</small></div>
          <div><b>{copy.filterDetail.visualFlaggedRate(issueRate)}</b><small>{evidence.issue_sample_count} flagged</small></div>
        </div>
      </section>

      {evidence.incidents.length > 0 && (
        <section className="visual-issue-timeline" aria-label={copy.filterDetail.visualTimeline}>
          <div className="visual-section-heading">
            <strong>{copy.filterDetail.visualTimeline}</strong>
            <small>0–{formatSeconds(evidence.episode_duration_seconds)}</small>
          </div>
          <div className="visual-timeline-track">
            {evidence.incidents.map((incident) => {
              const duration = Math.max(evidence.episode_duration_seconds, 0.001);
              const left = Math.min(100, Math.max(0, incident.start_timestamp / duration * 100));
              const width = Math.max(
                0.8,
                (incident.end_timestamp - incident.start_timestamp) / duration * 100,
              );
              return (
                <button
                  key={incident.id}
                  type="button"
                  className={`visual-timeline-marker issue-${incident.issue}`}
                  style={{ left: `${left}%`, width: `${Math.min(width, 100 - left)}%` }}
                  title={`${visualIssueLabel(copy, incident.issue)} · ${formatSeconds(incident.start_timestamp)}`}
                  aria-label={`${visualIssueLabel(copy, incident.issue)} ${formatSeconds(incident.start_timestamp)}`}
                  onClick={() => document
                    .querySelector(`#visual-incident-${safeDomId(incident.id)}`)
                    ?.scrollIntoView({ behavior: "smooth", block: "nearest" })}
                />
              );
            })}
          </div>
        </section>
      )}

      {evidence.incidents.length > 0 && (
        <div className="visual-evidence-toolbar">
          <label>
            <span>{copy.filterDetail.visualCamera}</span>
            <select value={camera} onChange={(event) => { setCamera(event.target.value); }}>
              <option value="all">{copy.filterDetail.visualAllCameras}</option>
              {cameras.map((name) => <option key={name} value={name}>{name}</option>)}
            </select>
          </label>
          <label>
            <span>{copy.filterDetail.visualIssueType}</span>
            <select value={issue} onChange={(event) => { setIssue(event.target.value); }}>
              <option value="all">{copy.filterDetail.visualAllIssues}</option>
              {issues.map((name) => (
                <option key={name} value={name}>{visualIssueLabel(copy, name)}</option>
              ))}
            </select>
          </label>
        </div>
      )}

      {systemIssues.map((row, index) => (
        <div className="visual-system-issue" key={`${String(row.camera)}-${index}`}>
          <strong>{copy.filterDetail.visualSystemIssue}</strong>
          <span>{String(row.camera ?? "-")} · {visualIssueLabel(copy, String(row.issue ?? ""))}</span>
        </div>
      ))}

      {evidence.incidents.length === 0 && systemIssues.length === 0 ? (
        <div className="visual-clean-state">
          <strong>{copy.filterDetail.visualClean}</strong>
          <span>{copy.filterDetail.visualSampledFrames(evidence.sampled_frame_count)} · {evidence.camera_count} cameras</span>
        </div>
      ) : evidence.incidents.length > 0 ? (
        <div className="visual-incident-grid">
          {incidents.map((incident) => (
            <VisualIncidentCard
              key={incident.id}
              copy={copy}
              projectId={projectId}
              episodeIndex={detail.episode_index}
              incident={incident}
              failedImages={failedImages}
              onImageError={(url) => { setFailedImages((current) => new Set(current).add(url)); }}
              onPreview={setPreview}
            />
          ))}
        </div>
      ) : null}

      {Object.keys(evidence.metrics).length > 0 && <section className="visual-metrics-disclosure">
        <button
          type="button"
          aria-label={copy.filterDetail.visualMetrics}
          aria-expanded={metricsOpen}
          onClick={() => { setMetricsOpen((open) => !open); }}
        >
          <span>{copy.filterDetail.visualMetrics}</span>
          <span>{metricsOpen ? "−" : "+"}</span>
        </button>
        {metricsOpen && <VisualMetricsCharts detail={detail} />}
      </section>}

      {preview && (
        <div className="visual-lightbox" role="dialog" aria-modal="true" aria-label={preview.alt}>
          <button type="button" onClick={() => { setPreview(null); }}>{copy.filterDetail.visualClosePreview}</button>
          <img src={preview.url} alt={preview.alt} />
          <strong>{copy.filterDetail.visualFrame} {preview.frame}</strong>
        </div>
      )}
    </div>
  );
}

function VisualIncidentCard({
  copy,
  projectId,
  episodeIndex,
  incident,
  failedImages,
  onImageError,
  onPreview,
}: {
  copy: Translation;
  projectId: string;
  episodeIndex: number;
  incident: VisualQualityIncident;
  failedImages: Set<string>;
  onImageError: (url: string) => void;
  onPreview: (preview: { url: string; alt: string; frame: number }) => void;
}) {
  return (
    <article
      className={`visual-incident-card issue-${incident.issue}`}
      id={`visual-incident-${safeDomId(incident.id)}`}
    >
      <header>
        <div>
          <span className="visual-issue-pill">{visualIssueLabel(copy, incident.issue)}</span>
          <strong>{incident.camera}</strong>
        </div>
        <small>{incident.sample_count} {copy.filterDetail.visualSamples}</small>
      </header>
      <div className="visual-incident-range">
        <b>
          {incident.start_frame === incident.end_frame
            ? `${copy.filterDetail.visualFrame} ${incident.start_frame}`
            : `${copy.filterDetail.visualFrame} ${incident.start_frame}–${incident.end_frame}`}
        </b>
        <span>
          {formatSeconds(incident.start_timestamp)}
          {incident.end_timestamp > incident.start_timestamp
            ? `–${formatSeconds(incident.end_timestamp)}`
            : ""}
        </span>
      </div>
      <div className="visual-evidence-strip">
        {incident.representative_frames.map((frame) => {
          const url = visualEvidenceUrl(projectId, episodeIndex, incident.camera, frame.frame, 640);
          const alt = `${visualIssueLabel(copy, incident.issue)} evidence at frame ${frame.frame} from ${incident.camera}`;
          return (
            <button
              type="button"
              className="visual-evidence-image"
              key={`${frame.frame}-${frame.timestamp}`}
              onClick={() => { onPreview({
                url: visualEvidenceUrl(projectId, episodeIndex, incident.camera, frame.frame, 1600),
                alt,
                frame: frame.frame,
              }); }}
            >
              {failedImages.has(url) ? (
                <span>{copy.filterDetail.visualImageUnavailable}</span>
              ) : (
                <img src={url} alt={alt} onError={() => { onImageError(url); }} />
              )}
              <small>{copy.filterDetail.visualFrame} {frame.frame}</small>
            </button>
          );
        })}
      </div>
      <footer>
        <span>{copy.filterDetail.visualObserved}: <b>{String(incident.worst_value)}</b></span>
        <span>{copy.filterDetail.visualThreshold}: <b>{String(incident.threshold)}</b></span>
      </footer>
    </article>
  );
}

function VisualMetricsCharts({ detail }: { detail: FilterDetail }) {
  const evidence = detail.visual_quality!;
  const thresholds = detail.thresholds.visual_quality ?? {};
  const definitions: {
    key: "sharpness" | "brightness" | "contrast";
    thresholds: number[];
  }[] = [
    { key: "sharpness", thresholds: [thresholds.blur_laplacian].filter(Number.isFinite) },
    { key: "brightness", thresholds: [thresholds.dark_mean, thresholds.bright_mean].filter(Number.isFinite) },
    { key: "contrast", thresholds: [thresholds.low_contrast_std].filter(Number.isFinite) },
  ];
  return (
    <div className="visual-camera-charts">
      {Object.entries(evidence.metrics).map(([camera, samples]) => (
        <section key={camera}>
          <strong>{camera}</strong>
          <div className="visual-metric-grid">
            {definitions.map((definition) => (
              <VisualMetricChart
                key={definition.key}
                label={definition.key}
                metric={definition.key}
                samples={samples}
                duration={evidence.episode_duration_seconds}
                thresholds={definition.thresholds}
              />
            ))}
          </div>
        </section>
      ))}
    </div>
  );
}

function VisualMetricChart({
  label,
  metric,
  samples,
  duration,
  thresholds,
}: {
  label: string;
  metric: "sharpness" | "brightness" | "contrast";
  samples: VisualQualityMetricSample[];
  duration: number;
  thresholds: number[];
}) {
  const values = samples
    .map((sample) => sample[metric])
    .filter((value): value is number => value !== null && Number.isFinite(value));
  const domain = [...values, ...thresholds];
  const min = Math.min(...domain, 0);
  const max = Math.max(...domain, 1);
  const span = Math.max(max - min, 1e-9);
  const y = (value: number) => 108 - ((value - min) / span) * 92;
  const points = samples
    .filter((sample) => sample[metric] !== null)
    .map((sample) => {
      const x = 8 + sample.timestamp / Math.max(duration, 0.001) * 704;
      return `${x.toFixed(1)},${y(sample[metric]!).toFixed(1)}`;
    })
    .join(" ");
  return (
    <div className="visual-metric-chart">
      <span>{label}</span>
      <svg viewBox="0 0 720 120" role="img" aria-label={`${label} over time`}>
        <rect x="0" y="0" width="720" height="120" rx="8" />
        {thresholds.map((threshold) => (
          <line
            className="visual-threshold-line"
            key={threshold}
            x1="0"
            x2="720"
            y1={y(threshold)}
            y2={y(threshold)}
          />
        ))}
        <polyline className="visual-metric-line" points={points} />
      </svg>
    </div>
  );
}

function visualEvidenceUrl(
  projectId: string,
  episodeIndex: number,
  camera: string,
  frame: number,
  width: number,
) {
  return apiUrl(`/api/projects/${projectId}/episodes/${episodeIndex}/visual-quality/frame?camera=${encodeURIComponent(camera)}&frame=${frame}&width=${width}`);
}

function visualIssueLabel(copy: Translation, issue: string) {
  return copy.filterDetail.visualIssueLabels[issue] ?? issue;
}

function formatSeconds(value: number) {
  return `${value.toFixed(value >= 10 ? 1 : 2)}s`;
}

function safeDomId(value: string) {
  return value.replaceAll(/[^a-zA-Z0-9_-]+/g, "-");
}

function KinematicConfigStrip({
  copy,
  detail,
  onUrdfUpload,
  onConfigSave,
  saving,
}: {
  copy: Translation;
  detail: FilterDetail;
  onUrdfUpload: (file: File) => void;
  onConfigSave: (config: Partial<FilterConfig>) => void;
  saving: boolean;
}) {
  const parameters = detail.parameters;
  const [endEffectorLink, setEndEffectorLink] = useState("");
  const [jointNames, setJointNames] = useState("");
  const [jointStateIndices, setJointStateIndices] = useState("");
  const [eefPositionIndices, setEefPositionIndices] = useState("");
  const [positionTolerance, setPositionTolerance] = useState("0.05");
  const [resolveTcpOffset, setResolveTcpOffset] = useState(true);

  useEffect(() => {
    setEndEffectorLink(String(parameters.end_effector_link ?? ""));
    setJointNames((parameters.joint_names as string[] | undefined)?.join(", ") ?? "");
    setJointStateIndices((parameters.joint_state_indices as number[] | undefined)?.join(", ") ?? "");
    setEefPositionIndices((parameters.eef_position_indices as number[] | undefined)?.join(", ") ?? "");
    setPositionTolerance(String(parameters.position_tolerance ?? 0.05));
    setResolveTcpOffset(Boolean(parameters.resolve_tcp_offset ?? true));
  }, [parameters]);

  const save = () => {
    onConfigSave({
      kinematics: {
        urdf_path: (parameters.urdf_path as string | null | undefined) ?? null,
        end_effector_link: endEffectorLink.trim() || null,
        joint_names: parseStringList(jointNames),
        joint_state_indices: parseNumberList(jointStateIndices),
        eef_position_indices: parseNumberList(eefPositionIndices),
        position_tolerance: Number(positionTolerance) || 0.05,
        resolve_tcp_offset: resolveTcpOffset,
      },
    });
  };

  return (
    <div className="kinematic-config">
      <label className="file-button">
        <span>{copy.kinematics.importUrdf}</span>
        <input
          aria-label={copy.kinematics.importUrdf}
          type="file"
          accept=".urdf"
          onChange={(event) => {
            const file = event.target.files?.[0];
            if (file) onUrdfUpload(file);
          }}
        />
      </label>
      <label>
        <span>{copy.kinematics.endEffectorLink}</span>
        <input
          aria-label={copy.kinematics.endEffectorLink}
          value={endEffectorLink}
          onChange={(event) => { setEndEffectorLink(event.target.value); }}
        />
      </label>
      <label>
        <span>{copy.kinematics.jointNames}</span>
        <input
          aria-label={copy.kinematics.jointNames}
          value={jointNames}
          onChange={(event) => { setJointNames(event.target.value); }}
        />
      </label>
      <label>
        <span>{copy.kinematics.jointStateIndices}</span>
        <input
          aria-label={copy.kinematics.jointStateIndices}
          value={jointStateIndices}
          onChange={(event) => { setJointStateIndices(event.target.value); }}
        />
      </label>
      <label>
        <span>{copy.kinematics.eefPositionIndices}</span>
        <input
          aria-label={copy.kinematics.eefPositionIndices}
          value={eefPositionIndices}
          onChange={(event) => { setEefPositionIndices(event.target.value); }}
        />
      </label>
      <label>
        <span>{copy.kinematics.tolerance}</span>
        <input
          aria-label={copy.kinematics.positionTolerance}
          type="number"
          step="0.01"
          value={positionTolerance}
          onChange={(event) => { setPositionTolerance(event.target.value); }}
        />
      </label>
      <label className="inline-toggle">
        <input
          aria-label={copy.kinematics.tcpOffset}
          type="checkbox"
          checked={resolveTcpOffset}
          onChange={(event) => { setResolveTcpOffset(event.target.checked); }}
        />
        <span>{copy.kinematics.tcpOffset}</span>
      </label>
      <button type="button" className="secondary compact" onClick={save} disabled={saving}>
        {saving ? copy.kinematics.saving : copy.kinematics.saveConfig}
      </button>
    </div>
  );
}

function parseStringList(value: string) {
  return value.split(",").map((item) => item.trim()).filter(Boolean);
}

function parseNumberList(value: string) {
  return value
    .split(",")
    .map((item) => Number(item.trim()))
    .filter((item) => Number.isFinite(item));
}

function SignalChart({ detail }: { detail: FilterDetail }) {
  const entries = Object.entries(detail.series).slice(0, 3);
  const threshold = Object.entries(detail.thresholds)[0]?.[1] ?? {};
  return (
    <div className="filter-chart">
      <div className="chart-labels">
        {entries.map(([name]) => <span key={name}>{name}</span>)}
        {Object.keys(threshold).map((name) => <b key={name}>{name}</b>)}
      </div>
      <svg viewBox="0 0 720 260" role="img" aria-label={`${detail.title} visualization`}>
        <rect x="0" y="0" width="720" height="260" rx="8" />
        <g className="grid">
          {Array.from({ length: 6 }, (_, index) => <line key={`h-${index}`} x1="0" x2="720" y1={index * 52} y2={index * 52} />)}
          {Array.from({ length: 9 }, (_, index) => <line key={`v-${index}`} y1="0" y2="260" x1={index * 90} x2={index * 90} />)}
        </g>
        {entries.map(([name, values], index) => (
          <polyline key={name} className={`series series-${index}`} points={polylinePoints(values, 720, 220, 20)} />
        ))}
        {detail.table_rows.slice(0, 12).map((row, index) => (
          <line
            className="flag-line"
            key={index}
            x1={Math.min(700, Number(row.frame ?? 0) * 4)}
            x2={Math.min(700, Number(row.frame ?? 0) * 4)}
            y1="20"
            y2="240"
          />
        ))}
      </svg>
    </div>
  );
}

function OrientationPanel({ detail }: { detail: FilterDetail }) {
  return (
    <div className="orientation-panel">
      <div className="axis-scene">
        <span className="axis x">x</span>
        <span className="axis y">y</span>
        <span className="axis z">z</span>
      </div>
      <SignalChart detail={detail} />
    </div>
  );
}

interface MetadataInspectionRow {
  kind?: string;
  check?: string;
  scope?: string;
  status?: string;
  label?: string;
  expected?: string;
  value?: string;
  detail?: string | null;
}

function metadataInspectionRows(detail: FilterDetail): MetadataInspectionRow[] {
  return detail.table_rows.filter((row) => row.kind === "inspection") as MetadataInspectionRow[];
}

function metadataInspectionLabel(copy: Translation, row: MetadataInspectionRow) {
  const check = String(row.check ?? "");
  return copy.filterDetail.metadataChecks[check] ?? row.label ?? check;
}

function metadataInspectionStatus(copy: Translation, status: string | undefined) {
  if (status === "warning") return copy.filterDetail.metadataStatusWarning;
  if (status === "info") return copy.filterDetail.metadataStatusInfo;
  return copy.filterDetail.metadataStatusPassed;
}

function MetadataCompletenessPanel({
  copy,
  detail,
}: {
  copy: Translation;
  detail: FilterDetail;
}) {
  const rows = metadataInspectionRows(detail);
  const summary = (detail.parameters.summary ?? {}) as {
    passed?: number;
    total_checks?: number;
    warnings?: number;
    infos?: number;
  };
  const passed = summary.passed ?? rows.filter((row) => row.status === "passed").length;
  const total = summary.total_checks ?? rows.length;
  const allPassed = detail.findings.length === 0;

  return (
    <div className="metadata-inspection-panel">
      <div className="metadata-inspection-summary">
        <strong>{copy.filterDetail.metadataSummary(passed, total)}</strong>
        <small>{allPassed ? copy.filterDetail.metadataAllPassed : copy.quality.issuesFound(detail.findings.length)}</small>
      </div>
      <div className="metadata-inspection-table">
        <div className="metadata-inspection-header">
          <span>{copy.filterDetail.metadataCheck}</span>
          <span>{copy.filterDetail.metadataScope}</span>
          <span>{copy.filterDetail.metadataExpected}</span>
          <span>{copy.filterDetail.metadataActual}</span>
          <span>{copy.status.passed}</span>
        </div>
        {rows.map((row) => (
          <div className="metadata-inspection-row" key={String(row.check)}>
            <strong>{metadataInspectionLabel(copy, row)}</strong>
            <span>
              {row.scope === "dataset"
                ? copy.filterDetail.metadataScopeDataset
                : copy.filterDetail.metadataScopeEpisode}
            </span>
            <span>{String(row.expected ?? "-")}</span>
            <span>
              {String(row.value ?? "-")}
              {row.detail ? <small>{`${copy.filterDetail.metadataDetail}: ${row.detail}`}</small> : null}
            </span>
            <span className={`inspection-status ${row.status ?? "passed"}`}>
              {metadataInspectionStatus(copy, row.status)}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}

function FilterRows({ copy, detail }: { copy: Translation; detail: FilterDetail }) {
  const rows = detail.table_rows.slice(0, 8);
  return (
    <div className="filter-table">
      {rows.length === 0 ? (
        <p>{detail.skipped_reason ? copy.filterDetail.needsConfig : copy.filterDetail.noFlaggedFrames}</p>
      ) : (
        rows.map((row, index) => (
          <div key={index}>
            <span>frame {String(row.frame ?? "-")}</span>
            <strong>{String(row.dimension ?? row.source ?? row.issue ?? row.status ?? row.camera ?? "-")}</strong>
            <small>
              {Object.entries(row)
                .filter(([key]) => key !== "frame")
                .slice(0, 4)
                .map(([key, value]) => `${key}: ${String(value)}`)
                .join(" · ")}
            </small>
          </div>
        ))
      )}
    </div>
  );
}

function polylinePoints(values: number[], width: number, height: number, top: number) {
  if (values.length === 0) return "";
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = Math.max(max - min, 1e-9);
  return values
    .map((value, index) => {
      const x = values.length === 1 ? 0 : (index / (values.length - 1)) * width;
      const y = top + height - ((value - min) / span) * height;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
}

function QualityReport({
  copy,
  quality,
  filterDetail,
  filterPending,
  pending,
  rerunPending,
  requiresRerun,
  archiveStatus,
  archivePending,
  archiveDisabled,
  onArchiveEpisode,
  onReview,
  onAddToPipeline,
  onOpenFilter,
}: {
  copy: Translation;
  quality: EpisodeQualityResult | null;
  filterDetail: FilterDetail | null;
  filterPending: boolean;
  pending: boolean;
  rerunPending: boolean;
  requiresRerun: boolean;
  archiveStatus: "archived" | "failed" | null;
  archivePending: boolean;
  archiveDisabled: boolean;
  onArchiveEpisode: () => void;
  onReview: (action: ReviewAction) => void;
  onAddToPipeline: () => void;
  onOpenFilter: (stageId: FilterStageId) => void;
}) {
  if (filterDetail || filterPending) {
    return (
      <FilterReport
        copy={copy}
        detail={filterDetail}
        filterPending={filterPending}
        quality={quality}
        decisionPending={pending}
        rerunPending={rerunPending}
        onReview={onReview}
        onAddToPipeline={onAddToPipeline}
      />
    );
  }
  return (
    <aside className="quality-panel">
      <div className="panel-heading">
        <span>{copy.quality.report}</span>
      </div>
      {quality ? (
        <div className="quality-body">
          {requiresRerun && (
            <div className="finding">
              <strong>{copy.quality.rerunRequired}</strong>
              <p>{copy.quality.rerunExplanation}</p>
            </div>
          )}
          <div className="quality-score">
            <span>{scoreLabel(quality.score, copy)}</span>
            <small>{statusLabel(quality.status, copy)}{copy.quality.sourceSeparator}{quality.source}</small>
          </div>
          <div className="score-list">
            <div>
              <span>{copy.quality.dataQuality}</span>
              <strong>
                {quality.data_quality_score === null
                  ? copy.quality.notEvaluated
                  : Math.round(quality.data_quality_score * 100)}
              </strong>
            </div>
            <div>
              <span>{copy.quality.taskSuccess}</span>
              <strong>
                {quality.task_success_score === null
                  ? copy.quality.notEvaluated
                  : Math.round(quality.task_success_score * 100)}
              </strong>
            </div>
            {Object.entries(quality.per_attribute_scores).map(([name, value]) => (
              <div key={name}>
                <span>{name.replaceAll("_", " ")}</span>
                <strong>{Math.round(value * 100)}</strong>
              </div>
            ))}
          </div>
          <div className="finding-list">
            <h3>{copy.quality.issuesFound(quality.findings.length)}</h3>
            {quality.findings.length === 0 ? (
              <p>{copy.quality.noFindings}</p>
            ) : (
              quality.findings.map((finding) => {
                const stageId = filterStageForFindingCode(finding.code);
                return stageId ? (
                  <button
                    type="button"
                    className="finding finding-button"
                    key={`${finding.code}-${finding.message}`}
                    onClick={() => { onOpenFilter(stageId); }}
                  >
                    {finding.message}
                  </button>
                ) : (
                  <div className="finding" key={`${finding.code}-${finding.message}`}>
                    {finding.message}
                  </div>
                );
              })
            )}
          </div>
          <ReviewTrail copy={copy} review={quality.review} />
          <ReviewActions
            copy={copy}
            stage={quality.review?.stage ?? "pending"}
            disabled={pending}
            onReview={onReview}
          />
          <div className="review-actions">
            <button className="secondary" disabled={pending} onClick={onAddToPipeline}>
              {rerunPending ? copy.viewer.cleaningSelected : copy.quality.rerunEpisode}
            </button>
            {/* 手动补传的入口。自动 sweep 只认「结果有变化」, 想重传就得从这儿点。 */}
            <button
              className="secondary"
              disabled={archivePending || archiveDisabled}
              onClick={onArchiveEpisode}
            >
              {archivePending
                ? copy.archive.archiving
                : archiveStatus === "archived"
                ? copy.archive.badgeArchived
                : copy.archive.archiveEpisode}
            </button>
          </div>
        </div>
      ) : (
        <div className="quality-empty">
          <strong>{copy.quality.notScored}</strong>
          <p>{copy.quality.runPipeline}</p>
        </div>
      )}
    </aside>
  );
}

function FilterReport({
  copy,
  detail,
  filterPending,
  quality,
  decisionPending,
  rerunPending,
  onReview,
  onAddToPipeline,
}: {
  copy: Translation;
  detail: FilterDetail | null;
  filterPending: boolean;
  quality: EpisodeQualityResult | null;
  decisionPending: boolean;
  rerunPending: boolean;
  onReview: (action: ReviewAction) => void;
  onAddToPipeline: () => void;
}) {
  return (
    <aside className="quality-panel">
      <div className="panel-heading">
        <span>{copy.filterDetail.detail}</span>
      </div>
      {filterPending || !detail ? (
        <div className="quality-empty"><strong>{copy.filterDetail.loadingShort}</strong></div>
      ) : (
        <div className="quality-body">
          <div className="quality-score">
            <span>{detail.status === "review" ? copy.status.review : detail.status === "passed" ? copy.status.passed : copy.status.skipped}</span>
            <small>{detail.title}</small>
          </div>
          {detail.stage_id === "metadata_completeness" ? (
            <>
              <div className="score-list">
                {Object.entries((detail.parameters.summary ?? {}) as Record<string, number>).map(([name, value]) => (
                  <div key={name}>
                    <span>{name.replaceAll("_", " ")}</span>
                    <strong>{String(value)}</strong>
                  </div>
                ))}
              </div>
              <div className="finding-list">
                <h3>{copy.quality.issuesFound(detail.findings.length)}</h3>
                {detail.findings.length === 0 ? (
                  <p>{copy.filterDetail.metadataAllPassed}</p>
                ) : (
                  detail.findings.map((finding) => (
                    <div className="finding" key={`${finding.code}-${finding.message}`}>{finding.message}</div>
                  ))
                )}
              </div>
              <details className="metadata-config-details">
                <summary>{copy.filterDetail.metadataConfig}</summary>
                <div className="score-list">
                  {Object.entries(detail.parameters)
                    .filter(([name]) => name !== "summary")
                    .map(([name, value]) => (
                      <div key={name}>
                        <span>{name.replaceAll("_", " ")}</span>
                        <strong>{Array.isArray(value) ? value.join(", ") || "-" : String(value ?? "-")}</strong>
                      </div>
                    ))}
                </div>
              </details>
            </>
          ) : (
            <>
              <div className="score-list">
                {Object.entries(detail.parameters).map(([name, value]) => (
                  <div key={name}>
                    <span>{name.replaceAll("_", " ")}</span>
                    <strong>{Array.isArray(value) ? value.join(", ") || "-" : String(value ?? "-")}</strong>
                  </div>
                ))}
              </div>
              <div className="finding-list">
                <h3>{copy.quality.issuesFound(detail.findings.length)}</h3>
                {detail.findings.map((finding) => (
                  <div className="finding" key={`${finding.code}-${finding.message}`}>{finding.message}</div>
                ))}
              </div>
            </>
          )}
          {quality && <ReviewTrail copy={copy} review={quality.review} />}
          {quality && (
            <ReviewActions
              copy={copy}
              stage={quality.review?.stage ?? "pending"}
              disabled={decisionPending}
              onReview={onReview}
            />
          )}
          <div className="review-actions">
            <button className="secondary span-all" disabled={decisionPending} onClick={onAddToPipeline}>
              {rerunPending ? copy.viewer.cleaningSelected : copy.quality.rerunEpisode}
            </button>
          </div>
        </div>
      )}
    </aside>
  );
}

/** 两段式审核的按钮组: 核验 → 批准, 两段都可驳回。终态不再给按钮。 */
function ReviewActions({
  copy,
  stage,
  disabled,
  onReview,
}: {
  copy: Translation;
  stage: ReviewStage;
  disabled: boolean;
  onReview: (action: ReviewAction) => void;
}) {
  if (stage === "approved" || stage === "rejected") {
    return (
      <div className="review-actions">
        <span className="review-stage span-all">
          {stage === "approved" ? copy.review.stageApproved : copy.review.stageRejected}
        </span>
      </div>
    );
  }
  return (
    <div className="review-actions">
      {stage === "pending" ? (
        <button disabled={disabled} onClick={() => { onReview("verify"); }}>
          {copy.review.verify}
        </button>
      ) : (
        <button disabled={disabled} onClick={() => { onReview("approve"); }}>
          {copy.review.approve}
        </button>
      )}
      <button className="secondary danger" disabled={disabled} onClick={() => { onReview("reject"); }}>
        {copy.review.reject}
      </button>
    </div>
  );
}

/** 谁在什么时候核验/批准/驳回了这一集。留痕的全部意义就在这儿。 */
function ReviewTrail({ copy, review }: { copy: Translation; review: EpisodeReview | null }) {
  // 驳回也占一个槽位, 所以标签要按 action 判 —— 否则「核验栏里写着已核验」会骗人。
  const entries: { label: string; decision: StageDecision }[] = [];
  if (review?.verification) {
    entries.push({
      label:
        review.verification.action === "reject"
          ? copy.review.rejectedAtVerification
          : copy.review.verifiedBy,
      decision: review.verification,
    });
  }
  if (review?.approval) {
    entries.push({
      label:
        review.approval.action === "reject"
          ? copy.review.rejectedAtApproval
          : copy.review.approvedBy,
      decision: review.approval,
    });
  }
  if (review?.manual) {
    entries.push({
      label: review.manual.action === "reject" ? copy.review.stageRejected : copy.review.decidedDirectly,
      decision: review.manual,
    });
  }
  if (entries.length === 0) {
    return (
      <div className="review-trail">
        <span className="review-stage">{copy.review.neverReviewed}</span>
      </div>
    );
  }
  return (
    <div className="review-trail">
      <h3>{copy.review.trail}</h3>
      {entries.map(({ label, decision }) => (
        <p key={`${label}-${decision.at}`}>
          <strong>{label}</strong>{" "}
          <span>
            {decision.actor.anonymous
              ? copy.review.anonymous
              : decision.actor.name || decision.actor.email || decision.actor.uuid}
          </span>{" "}
          <small>{new Date(decision.at).toLocaleString()}</small>
          {decision.note && <em>{decision.note}</em>}
        </p>
      ))}
      {review?.manual && <small className="review-hint">{copy.review.directHint}</small>}
    </div>
  );
}

function VlmSettingsPanel({
  copy,
  settings,
  onChange,
}: {
  copy: Translation;
  settings: VlmSettings;
  onChange: (settings: VlmSettings) => void;
}) {
  const update = (changes: Partial<VlmSettings>) => { onChange({ ...settings, ...changes }); };
  return (
    <div className="vlm-popover">
      <label className="checkbox-row">
        <input
          type="checkbox"
          aria-label={copy.vlm.enable}
          checked={settings.enabled}
          onChange={(event) => { update({ enabled: event.target.checked }); }}
        />
        {copy.vlm.enable}
      </label>
      <label>
        <span>{copy.vlm.provider}</span>
        <select
          aria-label="VLM Provider"
          value={settings.provider}
          onChange={(event) => { update({ provider: event.target.value }); }}
        >
          <option>OpenAI</option>
          <option>Gemini</option>
          <option>Local</option>
        </select>
      </label>
      <label>
        <span>{copy.vlm.model}</span>
        <input
          aria-label={copy.vlm.modelAria}
          value={settings.model}
          onChange={(event) => { update({ model: event.target.value }); }}
        />
      </label>
      <label>
        <span>{copy.vlm.apiBaseUrl}</span>
        <input
          aria-label="VLM API Base URL"
          placeholder="https://api.openai.com/v1"
          value={settings.api_base_url ?? ""}
          onChange={(event) => { update({ api_base_url: event.target.value || null }); }}
        />
      </label>
      <label>
        <span>{copy.vlm.apiKey}</span>
        <input
          aria-label="VLM API Key"
          type="password"
          placeholder={settings.api_key_configured ? copy.vlm.apiKeyConfiguredPlaceholder : copy.vlm.apiKeyPlaceholder}
          value={settings.api_key ?? ""}
          onChange={(event) => { update({ api_key: event.target.value || null }); }}
        />
        {settings.api_key_configured && !settings.api_key ? (
          <small>{copy.vlm.apiKeyConfigured}</small>
        ) : null}
      </label>
      <label>
        <span>{copy.vlm.sampleFrames}</span>
        <input
          aria-label="VLM Sample Frames"
          type="number"
          min={1}
          max={12}
          value={settings.sample_frames}
          onChange={(event) => { update({ sample_frames: Number(event.target.value) }); }}
        />
      </label>
      <label>
        <span>{copy.vlm.prompt}</span>
        <textarea
          aria-label="VLM Prompt"
          value={settings.prompt}
          onChange={(event) => { update({ prompt: event.target.value }); }}
        />
      </label>
    </div>
  );
}

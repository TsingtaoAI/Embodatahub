/**
 * 模型训练页面
 *
 * 训练是唯一会把触角伸出 RDS 进程的功能: 真正在跑的是宿主上的一个 setsid 进程, 后端只
 * 记账。所以这一页的诚实标准是「把账本原样摊开」—— 选哪张卡、为什么这张卡不能选、
 * checkpoint 落在哪、进程还在不在, 全都摆出来, 而不是给一个好看的进度条。
 *
 * 卡的选择由后端定(RDS 与别人的仿真/训练同机, 抢显存是不可接受的事故), 前端只呈现
 * 哪些可用、哪些不可用以及原因。
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import {
  createTrainingJob,
  deleteTrainingJob,
  getTrainingLogs,
  listTrainingConfigs,
  listTrainingGpus,
  listTrainingJobs,
  stopTrainingJob,
  type TrainingJob,
  type TrainingState,
} from "./api";
import type { Translation } from "./i18n";

const STATE_COLORS: Record<TrainingState, React.CSSProperties> = {
  pending: { background: "#F1F5F9", color: "#475569" },
  launching: { background: "#E0F2FE", color: "#075985" },
  running: { background: "#DCFCE7", color: "#166534" },
  succeeded: { background: "#DCFCE7", color: "#166534" },
  failed: { background: "#FEE2E2", color: "#991B1B" },
  stopped: { background: "#FEF3C7", color: "#92400E" },
  lost: { background: "#FFE4E6", color: "#9F1239" },
};

const ACTIVE_STATES: TrainingState[] = ["pending", "launching", "running"];

interface Properties {
  copy: Translation;
  projectId: string | null;
}

export default function TrainingPage({ copy, projectId }: Properties) {
  const label = copy.training;
  const queryClient = useQueryClient();

  const [runName, setRunName] = useState("");
  const [configId, setConfigId] = useState("");
  const [gpuCount, setGpuCount] = useState(1);
  const [maxSteps, setMaxSteps] = useState(20);
  const [logJobId, setLogJobId] = useState<string | null>(null);

  const gpus = useQuery({ queryKey: ["training-gpus"], queryFn: listTrainingGpus });
  const configs = useQuery({ queryKey: ["training-configs"], queryFn: listTrainingConfigs });
  const jobs = useQuery({ queryKey: ["training-jobs"], queryFn: listTrainingJobs });

  const selectedConfig = configId || configs.data?.[0]?.config_id || "";

  function refresh() {
    queryClient.invalidateQueries({ queryKey: ["training-jobs"] });
    queryClient.invalidateQueries({ queryKey: ["training-gpus"] });
  }

  const create = useMutation({
    mutationFn: () =>
      createTrainingJob({
        config_id: selectedConfig,
        run_name: runName.trim(),
        gpu_count: gpuCount,
        max_steps: maxSteps,
        // 血缘: 这个任务是拿哪些 project 的数据训的。训练本身跨语料, 所以只是记录。
        ...(projectId ? { project_ids: [projectId] } : {}),
      }),
    onSuccess: () => {
      setRunName("");
      refresh();
    },
  });

  const stop = useMutation({
    mutationFn: (jobId: string) => stopTrainingJob(jobId),
    onSuccess: refresh,
  });

  const remove = useMutation({
    mutationFn: (jobId: string) => deleteTrainingJob(jobId),
    onSuccess: (_result, jobId) => {
      if (logJobId === jobId) setLogJobId(null);
      refresh();
    },
  });

  const actionError = create.error ?? stop.error ?? remove.error;

  return (
    <section className="scan-page" style={pageStyle}>
      <div style={headerStyle}>
        <div>
          <h2 style={{ margin: 0, fontSize: "1.4rem" }}>{label.title}</h2>
          <p style={{ color: "#64748B", margin: "0.25rem 0 0" }}>{label.description}</p>
        </div>
        <button type="button" style={secondaryButton} onClick={refresh}>
          {gpus.isFetching || jobs.isFetching ? label.loading : label.refresh}
        </button>
      </div>

      {actionError && <div style={errorBox}>{(actionError).message}</div>}

      <div style={cardStyle}>
        <h3 style={cardHeading}>{label.gpuTitle}</h3>
        {gpus.error && <div style={errorBox}>{label.gpuUnavailable}</div>}
        {gpus.data?.length === 0 && <p style={mutedStyle}>{label.gpuEmpty}</p>}
        {gpus.data?.map((gpu) => (
          <div key={gpu.index} style={gpuRowStyle}>
            <strong style={{ minWidth: "4.5rem" }}>GPU{gpu.index}</strong>
            <span style={{ minWidth: "11rem", color: "#475569" }}>{gpu.name}</span>
            <span style={{ minWidth: "12rem", color: "#64748B" }}>
              {gpu.memory_free_mb} / {gpu.memory_total_mb} MiB {label.gpuFree}
            </span>
            <span style={{ ...gradeBadge, ...(gpu.eligible ? STATE_COLORS.running : STATE_COLORS.pending) }}>
              {gpu.eligible ? label.gpuEligible : label.gpuBlocked}
            </span>
            <span style={{ color: "#94A3B8", fontSize: "0.78rem" }}>
              {gpu.processes.length > 0 ? gpu.processes.join(", ") : label.gpuProcessNone}
            </span>
            {gpu.reason && (
              <span style={{ color: "#B45309", fontSize: "0.78rem" }}>{gpu.reason}</span>
            )}
          </div>
        ))}
      </div>

      <div style={cardStyle}>
        <h3 style={cardHeading}>{label.jobsTitle}</h3>
        <div style={formRowStyle}>
          <label style={fieldStyle}>
            <span style={fieldLabelStyle}>{label.configLabel}</span>
            <select
              value={selectedConfig}
              onChange={(event) => { setConfigId(event.target.value); }}
              style={inputStyle}
            >
              {(configs.data ?? []).map((config) => (
                <option key={config.config_id} value={config.config_id}>
                  {config.config_id}
                </option>
              ))}
            </select>
          </label>
          <label style={fieldStyle}>
            <span style={fieldLabelStyle}>{label.runName}</span>
            <input
              value={runName}
              onChange={(event) => { setRunName(event.target.value); }}
              placeholder="rds_smoke"
              title={label.runNameHint}
              style={inputStyle}
            />
          </label>
          <label style={fieldStyle}>
            <span style={fieldLabelStyle}>{label.gpuCount}</span>
            <select
              value={gpuCount}
              onChange={(event) => { setGpuCount(Number(event.target.value)); }}
              style={inputStyle}
            >
              {[1, 2, 3, 4].map((count) => (
                <option key={count} value={count}>
                  {count}
                </option>
              ))}
            </select>
          </label>
          <label style={fieldStyle}>
            <span style={fieldLabelStyle}>{label.maxSteps}</span>
            <input
              type="number"
              min={1}
              value={maxSteps}
              onChange={(event) => { setMaxSteps(Number(event.target.value)); }}
              style={inputStyle}
            />
          </label>
          <button
            type="button"
            style={primaryButton}
            disabled={create.isPending || !selectedConfig || !runName.trim()}
            onClick={() => { create.mutate(); }}
          >
            {create.isPending ? label.submitting : label.submit}
          </button>
        </div>

        {jobs.data?.length === 0 && <p style={mutedStyle}>{label.jobsEmpty}</p>}

        {(jobs.data?.length ?? 0) > 0 && (
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.85rem" }}>
            <thead>
              <tr>
                {[
                  label.colRun,
                  label.colState,
                  label.colGpus,
                  label.colStep,
                  label.colCreated,
                  label.colActions,
                ].map((heading) => (
                  <th key={heading} style={thStyle}>
                    {heading}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {jobs.data?.map((job) => (
                <JobRow
                  key={job.id}
                  job={job}
                  copy={copy}
                  logOpen={logJobId === job.id}
                  onToggleLog={() => { setLogJobId(logJobId === job.id ? null : job.id); }}
                  onStop={() => { stop.mutate(job.id); }}
                  onRemove={() => { remove.mutate(job.id); }}
                  stopping={stop.isPending && stop.variables === job.id}
                  removing={remove.isPending && remove.variables === job.id}
                />
              ))}
            </tbody>
          </table>
        )}

        {logJobId && <JobLog jobId={logJobId} copy={copy} />}
      </div>
    </section>
  );
}

interface JobRowProperties {
  job: TrainingJob;
  copy: Translation;
  logOpen: boolean;
  onToggleLog: () => void;
  onStop: () => void;
  onRemove: () => void;
  stopping: boolean;
  removing: boolean;
}

function JobRow({
  job,
  copy,
  logOpen,
  onToggleLog,
  onStop,
  onRemove,
  stopping,
  removing,
}: JobRowProperties) {
  const label = copy.training;
  const active = ACTIVE_STATES.includes(job.state);

  return (
    <tr>
      <td style={tdStyle}>
        <div style={{ fontWeight: 600 }}>{job.spec.run_name}</div>
        <div style={{ color: "#94A3B8", fontSize: "0.75rem" }}>{job.spec.config_id}</div>
      </td>
      <td style={tdStyle}>
        <span style={{ ...gradeBadge, ...STATE_COLORS[job.state] }}>
          {label.state[job.state]}
        </span>
        {job.error && <div style={{ color: "#DC2626", fontSize: "0.75rem" }}>{job.error}</div>}
      </td>
      <td style={tdStyle}>{job.spec.gpu_indexes.join(", ")}</td>
      <td style={tdStyle}>
        {job.last_step ?? "—"}
        <span style={{ color: "#94A3B8" }}> / {job.spec.max_steps}</span>
      </td>
      <td style={{ ...tdStyle, color: "#475569", whiteSpace: "nowrap" }}>
        {new Date(job.created_at).toLocaleString()}
      </td>
      <td style={tdStyle}>
        <div style={{ display: "flex", gap: "0.4rem", flexWrap: "wrap" }}>
          <button type="button" style={linkButton} onClick={onToggleLog}>
            {logOpen ? label.logsHide : label.logsShow}
          </button>
          <button
            type="button"
            style={linkButton}
            disabled={!active || stopping}
            onClick={onStop}
          >
            {stopping ? label.stopping : label.stop}
          </button>
          <button
            type="button"
            style={linkButton}
            disabled={active || removing}
            onClick={onRemove}
          >
            {removing ? label.removing : label.remove}
          </button>
        </div>
      </td>
    </tr>
  );
}

function JobLog({ jobId, copy }: { jobId: string; copy: Translation }) {
  const label = copy.training;
  const log = useQuery({
    queryKey: ["training-log", jobId],
    queryFn: () => getTrainingLogs(jobId, 0),
    refetchInterval: 3000,
  });
  const text = log.data?.text ?? "";

  return (
    <div style={{ marginTop: "0.75rem" }}>
      <div style={fieldLabelStyle}>{label.logsTitle}</div>
      <pre style={logStyle}>{text.trim() || label.logsEmpty}</pre>
    </div>
  );
}

const pageStyle: React.CSSProperties = {
  padding: "1.5rem",
  overflow: "auto",
  height: "100%",
};

const headerStyle: React.CSSProperties = {
  display: "flex",
  justifyContent: "space-between",
  alignItems: "flex-start",
  gap: "1rem",
  marginBottom: "1.25rem",
};

const cardStyle: React.CSSProperties = {
  border: "1px solid #E2E8F0",
  borderRadius: "8px",
  padding: "0.9rem 1rem",
  marginBottom: "1rem",
};

const cardHeading: React.CSSProperties = {
  margin: "0 0 0.6rem",
  fontSize: "0.95rem",
  color: "#334155",
};

const gpuRowStyle: React.CSSProperties = {
  display: "flex",
  gap: "0.75rem",
  alignItems: "baseline",
  flexWrap: "wrap",
  padding: "0.35rem 0",
  borderTop: "1px solid #F1F5F9",
  fontSize: "0.85rem",
};

const formRowStyle: React.CSSProperties = {
  display: "flex",
  gap: "0.75rem",
  alignItems: "flex-end",
  flexWrap: "wrap",
  marginBottom: "0.9rem",
};

const fieldStyle: React.CSSProperties = {
  display: "flex",
  flexDirection: "column",
  gap: "0.2rem",
};

const fieldLabelStyle: React.CSSProperties = {
  color: "#94A3B8",
  fontSize: "0.75rem",
};

const inputStyle: React.CSSProperties = {
  padding: "0.35rem 0.5rem",
  border: "1px solid #CBD5E1",
  borderRadius: "6px",
  fontSize: "0.85rem",
  minWidth: "8rem",
};

const primaryButton: React.CSSProperties = {
  padding: "0.4rem 1rem",
  background: "#2563EB",
  color: "#FFFFFF",
  border: "none",
  borderRadius: "6px",
  cursor: "pointer",
  fontWeight: 600,
  fontSize: "0.85rem",
};

const secondaryButton: React.CSSProperties = {
  padding: "0.4rem 1rem",
  background: "#F1F5F9",
  color: "#334155",
  border: "1px solid #CBD5E1",
  borderRadius: "6px",
  cursor: "pointer",
  fontWeight: 600,
  fontSize: "0.85rem",
  whiteSpace: "nowrap",
};

const linkButton: React.CSSProperties = {
  padding: "0.15rem 0.5rem",
  background: "#FFFFFF",
  color: "#334155",
  border: "1px solid #CBD5E1",
  borderRadius: "5px",
  cursor: "pointer",
  fontSize: "0.78rem",
  whiteSpace: "nowrap",
};

const thStyle: React.CSSProperties = {
  textAlign: "left",
  padding: "0.5rem 0.6rem",
  borderBottom: "2px solid #E2E8F0",
  color: "#64748B",
  fontWeight: 600,
  whiteSpace: "nowrap",
};

const tdStyle: React.CSSProperties = {
  padding: "0.5rem 0.6rem",
  borderBottom: "1px solid #F1F5F9",
  verticalAlign: "top",
};

const gradeBadge: React.CSSProperties = {
  display: "inline-block",
  fontSize: "0.75rem",
  padding: "0.1rem 0.45rem",
  borderRadius: "4px",
  fontWeight: 600,
  whiteSpace: "nowrap",
};

const mutedStyle: React.CSSProperties = {
  color: "#94A3B8",
  margin: "0.3rem 0",
  fontSize: "0.85rem",
};

const logStyle: React.CSSProperties = {
  margin: 0,
  maxHeight: "16rem",
  overflow: "auto",
  padding: "0.6rem 0.75rem",
  background: "#0F172A",
  color: "#E2E8F0",
  borderRadius: "6px",
  fontSize: "0.78rem",
  lineHeight: 1.45,
  whiteSpace: "pre-wrap",
};

const errorBox: React.CSSProperties = {
  marginBottom: "1rem",
  padding: "0.75rem",
  background: "#FEF2F2",
  border: "1px solid #FECACA",
  borderRadius: "6px",
  color: "#DC2626",
  fontSize: "0.9rem",
};

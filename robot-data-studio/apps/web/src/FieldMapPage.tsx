/**
 * HDF5 字段映射编辑器
 *
 * 私有采集格式接入的门槛从来不是"能不能读", 而是"愿不愿意为一个数据集写解析器"。
 * 这里把后端探查出来的结构摆给用户看, 自动预填一份建议映射, 用户点几下就能改对,
 * 保存成 sidecar JSON —— 原始 HDF5 一个字节都不动。
 */

import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import {
  inspectDataset,
  readFieldMap,
  saveFieldMap,
  type HDF5FieldMapping,
  type HDF5Structure,
} from "./api";
import type { Translation } from "./i18n";
import PathPicker from "./PathPicker";

type Layout = "glob" | "group";

interface Properties {
  copy: Translation;
  initialPath?: string;
  onImportDataset: (path: string) => void;
}

export default function FieldMapPage({ copy, initialPath = "", onImportDataset }: Properties) {
  const label = copy.fieldMap;
  const [path, setPath] = useState(initialPath);
  const [structure, setStructure] = useState<HDF5Structure | null>(null);
  const [mapping, setMapping] = useState<HDF5FieldMapping | null>(null);
  const [layout, setLayout] = useState<Layout>("glob");

  const inspectMutation = useMutation({
    mutationFn: async (target: string) => {
      const inspected = await inspectDataset(target);
      // 已存过的映射优先: 用户回来改的是自己上次写的那份, 不是在跟自动建议打架。
      const existing = await readFieldMap(target).catch(() => null);
      return { inspected, existing };
    },
    onSuccess: ({ inspected, existing }) => {
      const next = existing ?? inspected.suggested_fieldmap;
      setStructure(inspected);
      setMapping(next);
      setLayout(next.episode_group ? "group" : "glob");
      saveMutation.reset();
    },
  });

  const saveMutation = useMutation({
    mutationFn: (payload: HDF5FieldMapping) => saveFieldMap(path, payload),
  });

  const nodes = structure?.nodes ?? [];
  const datasetPaths = nodes.filter((node) => node.kind === "dataset").map((node) => node.path);

  function update(patch: Partial<HDF5FieldMapping>) {
    setMapping((current) => (current ? { ...current, ...patch } : current));
  }

  function handleSave() {
    if (!mapping) return;
    // glob 模式下 episode_group 必须清掉, 否则后端会优先走组模式, 用户会以为自己的 glob 没生效。
    saveMutation.mutate({ ...mapping, episode_group: layout === "group" ? mapping.episode_group : null });
  }

  const canSave =
    mapping !== null &&
    path.trim().length > 0 &&
    mapping.action_dataset.trim().length > 0 &&
    (layout === "glob"
      ? mapping.episode_glob.trim().length > 0
      : (mapping.episode_group ?? "").trim().length > 0);

  return (
    <section className="fieldmap-page" style={pageStyle}>
      <div style={{ marginBottom: "1rem" }}>
        <h2 style={{ margin: 0, fontSize: "1.4rem" }}>{label.title}</h2>
        <p style={{ color: "#64748B", margin: "0.25rem 0 0" }}>{label.description}</p>
      </div>

      <form
        style={{ display: "flex", gap: "0.6rem", alignItems: "flex-end", marginBottom: "1.25rem" }}
        onSubmit={(event) => {
          event.preventDefault();
          if (path.trim()) inspectMutation.mutate(path);
        }}
      >
        <PathPicker
          copy={copy}
          label={label.pathLabel}
          value={path}
          placeholder="/data/private_arm"
          style={{ flex: 1 }}
          onChange={setPath}
        />
        <button type="submit" disabled={inspectMutation.isPending || !path.trim()} style={primaryButton}>
          {inspectMutation.isPending ? label.inspecting : label.inspect}
        </button>
      </form>

      {inspectMutation.error && (
        <div style={errorBox}>{(inspectMutation.error).message}</div>
      )}

      {structure && mapping && (
        <>
          <div style={{ ...panelStyle, marginBottom: "1.25rem" }}>
            <div style={{ display: "flex", justifyContent: "space-between", gap: "1rem" }}>
              <strong style={{ fontSize: "0.9rem" }}>{label.structure}</strong>
              <span style={{ fontSize: "0.8rem", color: "#64748B" }}>
                {label.fileCount(structure.file_count)}
              </span>
            </div>
            <div style={{ fontSize: "0.78rem", color: "#94A3B8", marginTop: "0.3rem" }}>
              {structure.inspected_file}
            </div>
            <ul aria-label={label.structure} style={nodeListStyle}>
              {nodes.map((node) => (
                <li key={node.path} style={nodeItemStyle}>
                  <span style={{ color: node.kind === "group" ? "#7C3AED" : "#0F172A" }}>
                    {node.path}
                  </span>
                  {node.shape && (
                    <span style={{ color: "#94A3B8" }}> {`[${node.shape.join(" × ")}]`}</span>
                  )}
                  {node.dtype && <span style={{ color: "#94A3B8" }}> {node.dtype}</span>}
                </li>
              ))}
            </ul>
            {structure.truncated && (
              <div style={{ fontSize: "0.78rem", color: "#92400E" }}>{label.truncatedNodes}</div>
            )}
          </div>

          <div style={panelStyle}>
            <div style={{ display: "flex", alignItems: "center", gap: "0.75rem", marginBottom: "0.9rem" }}>
              <strong style={{ fontSize: "0.9rem" }}>{label.layout}</strong>
              <div role="radiogroup" aria-label={label.layout} style={{ display: "flex", gap: "0.4rem" }}>
                {(["glob", "group"] as const).map((value) => (
                  <button
                    key={value}
                    type="button"
                    role="radio"
                    aria-checked={layout === value}
                    onClick={() => { setLayout(value); }}
                    style={layout === value ? activeToggle : toggle}
                  >
                    {value === "glob" ? label.oneFilePerEpisode : label.oneFileManyEpisodes}
                  </button>
                ))}
              </div>
            </div>

            {layout === "glob" ? (
              <Field label={label.episodeGlob} hint={label.episodeGlobHint}>
                <input
                  aria-label={label.episodeGlob}
                  value={mapping.episode_glob}
                  onChange={(event) => { update({ episode_glob: event.target.value }); }}
                  style={inputStyle}
                />
              </Field>
            ) : (
              <Field label={label.episodeGroup} hint={label.episodeGroupHint}>
                <input
                  aria-label={label.episodeGroup}
                  value={mapping.episode_group ?? ""}
                  onChange={(event) => { update({ episode_group: event.target.value }); }}
                  style={inputStyle}
                />
              </Field>
            )}

            <p style={{ fontSize: "0.78rem", color: "#94A3B8", margin: "0.75rem 0 0" }}>
              {label.suggestions}
            </p>

            <div style={gridStyle}>
              <DatasetPicker
                label={label.actionDataset}
                value={mapping.action_dataset}
                options={datasetPaths}
                onChange={(value) => { update({ action_dataset: value }); }}
              />
              <DatasetPicker
                label={`${label.stateDataset} (${label.optional})`}
                value={mapping.state_dataset ?? ""}
                options={datasetPaths}
                onChange={(value) => { update({ state_dataset: value || null }); }}
              />
              <DatasetPicker
                label={`${label.timestampDataset} (${label.optional})`}
                value={mapping.timestamp_dataset ?? ""}
                options={datasetPaths}
                onChange={(value) => { update({ timestamp_dataset: value || null }); }}
              />
              <DatasetPicker
                label={`${label.imageDataset} (${label.optional})`}
                value={mapping.image_dataset ?? ""}
                options={datasetPaths}
                onChange={(value) => { update({ image_dataset: value || null }); }}
              />
              <Field label={label.fps}>
                <input
                  aria-label={label.fps}
                  type="number"
                  min="0.1"
                  step="0.1"
                  value={mapping.fps}
                  onChange={(event) => { update({ fps: Number(event.target.value) }); }}
                  style={inputStyle}
                />
              </Field>
              <Field label={label.robotType}>
                <input
                  aria-label={label.robotType}
                  value={mapping.robot_type}
                  onChange={(event) => { update({ robot_type: event.target.value }); }}
                  style={inputStyle}
                />
              </Field>
            </div>

            {!mapping.action_dataset.trim() && (
              <div style={{ fontSize: "0.82rem", color: "#B45309", marginTop: "0.6rem" }}>
                {label.actionRequired}
              </div>
            )}

            <div style={{ display: "flex", alignItems: "center", gap: "0.75rem", marginTop: "1rem" }}>
              <button type="button" disabled={!canSave || saveMutation.isPending} onClick={handleSave} style={primaryButton}>
                {saveMutation.isPending ? label.saving : label.save}
              </button>
              {saveMutation.error && (
                <span style={{ fontSize: "0.82rem", color: "#DC2626" }}>
                  {(saveMutation.error).message}
                </span>
              )}
              {saveMutation.data && (
                <>
                  <span style={{ fontSize: "0.82rem", color: "#166534" }}>
                    {label.saved(saveMutation.data.episode_count)}
                  </span>
                  <button type="button" onClick={() => { onImportDataset(path); }} style={linkButton}>
                    {label.importDataset}
                  </button>
                </>
              )}
            </div>

            <div style={{ fontSize: "0.78rem", color: "#94A3B8", marginTop: "0.75rem" }}>
              {label.fieldmapPath}: {structure.fieldmap_path}
              {structure.existing_fieldmap && ` · ${label.existing}`}
            </div>
          </div>
        </>
      )}
    </section>
  );
}

function Field({
  label,
  hint,
  children,
}: {
  label: string;
  hint?: string;
  children: React.ReactNode;
}) {
  return (
    <label style={labelStyle}>
      <span>{label}</span>
      {children}
      {hint && <span style={{ fontSize: "0.75rem", color: "#94A3B8", fontWeight: 400 }}>{hint}</span>}
    </label>
  );
}

function DatasetPicker({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: string;
  options: string[];
  onChange: (value: string) => void;
}) {
  // 自动建议可能给出列表里没有的路径, 补进去免得 select 静默显示成空。
  const choices = value && !options.includes(value) ? [value, ...options] : options;
  return (
    <Field label={label}>
      <select
        aria-label={label}
        value={value}
        onChange={(event) => { onChange(event.target.value); }}
        style={inputStyle}
      >
        <option value="">—</option>
        {choices.map((option) => (
          <option key={option} value={option}>
            {option}
          </option>
        ))}
      </select>
    </Field>
  );
}

const pageStyle: React.CSSProperties = {
  padding: "1.5rem",
  overflow: "auto",
  height: "100%",
};

const panelStyle: React.CSSProperties = {
  border: "1px solid #E2E8F0",
  borderRadius: "8px",
  padding: "1rem",
  background: "white",
};

const gridStyle: React.CSSProperties = {
  display: "grid",
  gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
  gap: "0.75rem",
  marginTop: "0.75rem",
};

const labelStyle: React.CSSProperties = {
  display: "flex",
  flexDirection: "column",
  gap: "0.3rem",
  fontSize: "0.85rem",
  fontWeight: 500,
  color: "#334155",
};

const inputStyle: React.CSSProperties = {
  padding: "0.4rem 0.6rem",
  border: "1px solid #CBD5E1",
  borderRadius: "4px",
  fontSize: "0.9rem",
  background: "white",
};

const nodeListStyle: React.CSSProperties = {
  listStyle: "none",
  margin: "0.75rem 0 0",
  padding: "0.6rem 0.75rem",
  maxHeight: "14rem",
  overflow: "auto",
  background: "#F8FAFC",
  borderRadius: "6px",
  fontFamily: "monospace",
  fontSize: "0.78rem",
};

const nodeItemStyle: React.CSSProperties = {
  padding: "0.1rem 0",
  whiteSpace: "pre-wrap",
};

const primaryButton: React.CSSProperties = {
  padding: "0.5rem 1.3rem",
  background: "#2563EB",
  color: "white",
  border: "none",
  borderRadius: "6px",
  cursor: "pointer",
  fontWeight: 600,
  fontSize: "0.9rem",
  whiteSpace: "nowrap",
};

const toggle: React.CSSProperties = {
  padding: "0.3rem 0.7rem",
  background: "#F1F5F9",
  color: "#475569",
  border: "1px solid #CBD5E1",
  borderRadius: "6px",
  cursor: "pointer",
  fontSize: "0.82rem",
};

const activeToggle: React.CSSProperties = {
  ...toggle,
  background: "#DBEAFE",
  color: "#1D4ED8",
  borderColor: "#93C5FD",
  fontWeight: 600,
};

const linkButton: React.CSSProperties = {
  padding: 0,
  background: "none",
  border: "none",
  color: "#2563EB",
  cursor: "pointer",
  fontWeight: 600,
  fontSize: "0.82rem",
  whiteSpace: "nowrap",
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

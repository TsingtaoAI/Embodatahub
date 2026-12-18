/**
 * 批量元数据扫描页面
 *
 * 拿到一批陌生数据集时先摸底: 后端只读元信息(LeRobot 读 info.json、HDF5 只读 shape),
 * 不解码图像荷载, 所以 GB 级数据集也能秒级扫完。
 * 扫不出格式但看得出是 HDF5 的条目会引导去配字段映射 —— 那正是私有格式接入的入口。
 */

import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { scanDatasets, type ScanResult, type ScannedDataset } from "./api";
import type { Translation } from "./i18n";
import PathPicker from "./PathPicker";

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  const units = ["KB", "MB", "GB", "TB"];
  let value = bytes / 1024;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${value.toFixed(1)} ${units[unit]}`;
}

const CSV_HEADERS = [
  "name",
  "path",
  "kind",
  "format",
  "size_bytes",
  "total_episodes",
  "total_frames",
  "fps",
  "duration_seconds",
  "cameras",
];

function csvCell(value: unknown): string {
  const text = value === null || value === undefined ? "" : String(value);
  return /[",\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
}

export function toCsv(rows: ScannedDataset[]): string {
  const lines = [CSV_HEADERS.join(",")];
  for (const row of rows) {
    lines.push(
      [
        row.name,
        row.path,
        row.kind,
        row.format_label ?? row.format ?? "",
        row.size_bytes,
        row.total_episodes ?? "",
        row.total_frames ?? "",
        row.fps ?? "",
        row.duration_seconds ?? "",
        row.video_keys.join("|"),
      ]
        .map(csvCell)
        .join(","),
    );
  }
  return lines.join("\n");
}

/** UTF-8 BOM: 不写的话 Excel 打开中文表头是乱码。 */
const BOM = "\uFEFF";

export function downloadCsv(filename: string, content: string): void {
  const blob = new Blob([BOM + content], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}

interface Properties {
  copy: Translation;
  onOpenFieldMap: (path: string) => void;
  onImportDataset: (path: string) => void;
}

export default function ScanPage({ copy, onOpenFieldMap, onImportDataset }: Properties) {
  const label = copy.scan;
  const [rootPath, setRootPath] = useState("");
  const [result, setResult] = useState<ScanResult | null>(null);

  const scanMutation = useMutation({
    mutationFn: (path: string) => scanDatasets(path),
    onSuccess: (data) => { setResult(data); },
  });

  const rows = result?.datasets ?? [];

  return (
    <section className="scan-page" style={pageStyle}>
      <div style={{ marginBottom: "1rem" }}>
        <h2 style={{ margin: 0, fontSize: "1.4rem" }}>{label.title}</h2>
        <p style={{ color: "#64748B", margin: "0.25rem 0 0" }}>{label.description}</p>
      </div>

      <form
        style={{ display: "flex", gap: "0.6rem", alignItems: "flex-end", marginBottom: "1.25rem" }}
        onSubmit={(event) => {
          event.preventDefault();
          if (rootPath.trim()) scanMutation.mutate(rootPath);
        }}
      >
        <PathPicker
          copy={copy}
          label={label.rootPath}
          value={rootPath}
          placeholder="Enter a local dataset path"
          style={{ flex: 1 }}
          onChange={setRootPath}
        />
        <button
          type="submit"
          disabled={scanMutation.isPending || !rootPath.trim()}
          style={primaryButton}
        >
          {scanMutation.isPending ? label.scanning : label.runScan}
        </button>
      </form>

      {scanMutation.error && (
        <div style={errorBox}>{(scanMutation.error).message}</div>
      )}

      {result && (
        <>
          <div
            style={{
              display: "flex",
              gap: "1.5rem",
              flexWrap: "wrap",
              marginBottom: "1rem",
              fontSize: "0.9rem",
            }}
          >
            <Stat label={label.datasets} value={String(result.dataset_count)} />
            <Stat label={label.unmapped} value={String(result.unmapped_count)} />
            <Stat label={label.totalSize} value={formatBytes(result.total_size_bytes)} />
            <Stat label={label.scannedAt} value={result.scanned_at} />
          </div>

          <div style={{ display: "flex", gap: "0.6rem", alignItems: "center", marginBottom: "0.75rem" }}>
            <button
              type="button"
              disabled={rows.length === 0}
              onClick={() => { downloadCsv("robot-data-scan.csv", toCsv(rows)); }}
              style={secondaryButton}
            >
              {label.exportCsv}
            </button>
            {result.unmapped_count > 0 && (
              <span style={{ fontSize: "0.82rem", color: "#92400E" }}>{label.unmappedHint}</span>
            )}
            {result.truncated && (
              <span style={{ fontSize: "0.82rem", color: "#64748B" }}>{label.truncated}</span>
            )}
          </div>

          {rows.length === 0 ? (
            <p style={{ color: "#94A3B8" }}>{label.empty}</p>
          ) : (
            <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.85rem" }}>
              <thead>
                <tr>
                  {[
                    label.name,
                    label.format,
                    label.size,
                    label.episodes,
                    label.frames,
                    label.duration,
                    label.fps,
                    label.cameras,
                    label.actions,
                  ].map((heading) => (
                    <th key={heading} style={thStyle}>
                      {heading}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={row.path}>
                    <td style={tdStyle}>
                      <div style={{ fontWeight: 600 }}>{row.name}</div>
                      <div style={{ color: "#94A3B8", fontSize: "0.75rem" }}>{row.path}</div>
                    </td>
                    <td style={tdStyle}>
                      {row.kind === "dataset" ? (
                        <span style={formatBadge}>{row.format_label ?? row.format}</span>
                      ) : (
                        <span style={unmappedBadge}>{label.unmapped}</span>
                      )}
                    </td>
                    <td style={tdStyle}>{formatBytes(row.size_bytes)}</td>
                    <td style={tdStyle}>{row.total_episodes ?? "—"}</td>
                    <td style={tdStyle}>{row.total_frames ?? "—"}</td>
                    <td style={tdStyle}>
                      {row.duration_seconds === null ? "—" : `${row.duration_seconds}s`}
                    </td>
                    <td style={tdStyle}>{row.fps ?? "—"}</td>
                    <td style={tdStyle}>
                      {row.video_keys.length > 0 ? row.video_keys.join(", ") : "—"}
                    </td>
                    <td style={tdStyle}>
                      <div style={{ display: "flex", gap: "0.4rem" }}>
                        {row.kind !== "dataset" && (
                          <button
                            type="button"
                            onClick={() => { onOpenFieldMap(row.path); }}
                            style={{ ...linkButton, color: "#B45309" }}
                          >
                            {label.configureFieldMap}
                          </button>
                        )}
                        {row.kind === "dataset" && (
                          <button
                            type="button"
                            onClick={() => { onImportDataset(row.path); }}
                            style={linkButton}
                          >
                            {label.importDataset}
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </>
      )}
    </section>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <div style={{ color: "#94A3B8", fontSize: "0.78rem" }}>{label}</div>
      <div style={{ fontWeight: 700, color: "#1E293B" }}>{value}</div>
    </div>
  );
}

const pageStyle: React.CSSProperties = {
  padding: "1.5rem",
  overflow: "auto",
  height: "100%",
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

const secondaryButton: React.CSSProperties = {
  padding: "0.4rem 1rem",
  background: "#F1F5F9",
  color: "#334155",
  border: "1px solid #CBD5E1",
  borderRadius: "6px",
  cursor: "pointer",
  fontWeight: 600,
  fontSize: "0.85rem",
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

const formatBadge: React.CSSProperties = {
  fontSize: "0.75rem",
  padding: "0.1rem 0.45rem",
  borderRadius: "4px",
  background: "#DCFCE7",
  color: "#166534",
  whiteSpace: "nowrap",
};

const unmappedBadge: React.CSSProperties = {
  fontSize: "0.75rem",
  padding: "0.1rem 0.45rem",
  borderRadius: "4px",
  background: "#FEF3C7",
  color: "#92400E",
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

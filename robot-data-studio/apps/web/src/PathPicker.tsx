/**
 * 服务器路径选择器
 *
 * 输入框照旧可以手打 —— 但陌生目录的路径没人愿意手打, 所以配一个可点选的浏览面板。
 * 注意这是**服务器上的**路径: 浏览器弹不出原生文件夹对话框, 导入页那个"选择文件夹"
 * 是把本地文件上传上去, 对只想扫元信息的场景没意义。
 */

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { listDirectory, type FsEntry } from "./api";
import type { Translation } from "./i18n";

interface Props {
  copy: Translation;
  label: string;
  value: string;
  placeholder?: string;
  /** 让调用方决定它在表单行里怎么撑开; 面板本体不需要知道外面是 flex 还是 grid。 */
  style?: React.CSSProperties;
  /**
   * "inline" = 自带样式(扫描页/字段映射页这类整页内联样式的宿主);
   * "host" = 不写内联样式, 交给宿主的 CSS(导入页 .import-bar 那套原生控件)。
   * 两种宿主的控件语言不一样, 硬套一种必然在另一边显得格格不入。
   */
  variant?: "inline" | "host";
  onChange: (value: string) => void;
}

export default function PathPicker({
  copy,
  label,
  value,
  placeholder,
  style,
  variant = "inline",
  onChange,
}: Props) {
  const picker = copy.pathPicker;
  const host = variant === "host";
  const [open, setOpen] = useState(false);
  /** 面板自己所在的位置, 和输入框解耦: 逛到别处不该顺手改掉已经填好的路径。 */
  const [browsePath, setBrowsePath] = useState("");

  const listing = useQuery({
    queryKey: ["fs-list", browsePath],
    queryFn: () => listDirectory(browsePath),
    enabled: open,
    retry: false,
  });

  function toggle() {
    if (!open) setBrowsePath(value.trim());
    setOpen((current) => !current);
  }

  function choose(entry: FsEntry) {
    if (entry.kind === "dir") {
      setBrowsePath(entry.path);
      return;
    }
    // HDF5 文件本身就是可用的数据集根, 直接选走不用再点一次。
    onChange(entry.path);
    setOpen(false);
  }

  const segments = breadcrumb(listing.data?.path ?? browsePath);

  return (
    <div className={host ? "path-picker" : undefined} style={host ? undefined : { ...labelStyle, ...style }}>
      <span>{label}</span>
      <div
        className={host ? "path-picker-row" : undefined}
        style={host ? undefined : { display: "flex", gap: "0.4rem", alignItems: "stretch" }}
      >
        <input
          aria-label={label}
          value={value}
          placeholder={placeholder}
          onChange={(event) => onChange(event.target.value)}
          style={host ? undefined : { ...inputStyle, flex: 1 }}
        />
        <button
          type="button"
          aria-expanded={open}
          onClick={toggle}
          className={host ? "path-picker-toggle" : undefined}
          style={host ? undefined : secondaryBtn}
        >
          {open ? picker.hide : picker.browse}
        </button>
      </div>

      {open && (
        <div style={panelStyle}>
          <div style={{ display: "flex", alignItems: "center", gap: "0.4rem", flexWrap: "wrap" }}>
            <button
              type="button"
              onClick={() => setBrowsePath(listing.data?.parent ?? browsePath)}
              disabled={!listing.data?.parent}
              style={secondaryBtn}
            >
              {picker.up}
            </button>
            <div style={breadcrumbStyle}>
              <button type="button" onClick={() => setBrowsePath("/")} style={crumbBtn}>
                {picker.root}
              </button>
              {segments.map((segment) => (
                <button
                  key={segment.path}
                  type="button"
                  onClick={() => setBrowsePath(segment.path)}
                  style={crumbBtn}
                >
                  {segment.name}
                </button>
              ))}
            </div>
            <button
              type="button"
              onClick={() => {
                onChange(listing.data?.path ?? browsePath);
                setOpen(false);
              }}
              style={{ ...primaryBtn, marginLeft: "auto" }}
            >
              {picker.choose}
            </button>
          </div>

          {listing.isPending && (
            <div style={{ ...hintStyle, color: "#94A3B8" }}>{label}</div>
          )}
          {listing.error && (
            <div style={{ ...hintStyle, color: "#DC2626" }}>{(listing.error as Error).message}</div>
          )}
          {listing.data && listing.data.entries.length === 0 && (
            <div style={{ ...hintStyle, color: "#94A3B8" }}>{picker.empty}</div>
          )}

          <ul aria-label={picker.browse} style={entryListStyle}>
            {(listing.data?.entries ?? []).map((entry) => (
              <li key={entry.path}>
                <button type="button" onClick={() => choose(entry)} style={entryBtn}>
                  <span>{entry.kind === "dir" ? "📁" : "🧩"} {entry.name}</span>
                  {entry.has_fieldmap && <span style={mapBadge}>{picker.hasFieldmap}</span>}
                </button>
              </li>
            ))}
          </ul>

          {listing.data?.truncated && (
            <div style={{ ...hintStyle, color: "#92400E" }}>{picker.truncated}</div>
          )}
        </div>
      )}
    </div>
  );
}

function breadcrumb(path: string): Array<{ name: string; path: string }> {
  const parts = path.split("/").filter(Boolean);
  const segments: Array<{ name: string; path: string }> = [];
  let accumulated = "";
  for (const part of parts) {
    accumulated += `/${part}`;
    segments.push({ name: part, path: accumulated });
  }
  return segments;
}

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
};

const secondaryBtn: React.CSSProperties = {
  padding: "0.4rem 0.8rem",
  background: "#F1F5F9",
  color: "#334155",
  border: "1px solid #CBD5E1",
  borderRadius: "6px",
  cursor: "pointer",
  fontWeight: 600,
  fontSize: "0.82rem",
  whiteSpace: "nowrap",
};

const primaryBtn: React.CSSProperties = {
  padding: "0.4rem 0.9rem",
  background: "#2563EB",
  color: "white",
  border: "none",
  borderRadius: "6px",
  cursor: "pointer",
  fontWeight: 600,
  fontSize: "0.82rem",
  whiteSpace: "nowrap",
};

const panelStyle: React.CSSProperties = {
  marginTop: "0.4rem",
  padding: "0.6rem",
  border: "1px solid #E2E8F0",
  borderRadius: "8px",
  background: "#F8FAFC",
};

const breadcrumbStyle: React.CSSProperties = {
  display: "flex",
  alignItems: "center",
  gap: "0.15rem",
  flexWrap: "wrap",
  fontSize: "0.78rem",
};

const crumbBtn: React.CSSProperties = {
  padding: "0.15rem 0.3rem",
  background: "none",
  border: "none",
  color: "#2563EB",
  cursor: "pointer",
  fontSize: "0.78rem",
};

const entryListStyle: React.CSSProperties = {
  listStyle: "none",
  margin: "0.5rem 0 0",
  padding: 0,
  maxHeight: "13rem",
  overflow: "auto",
};

const entryBtn: React.CSSProperties = {
  display: "flex",
  alignItems: "center",
  gap: "0.4rem",
  width: "100%",
  padding: "0.3rem 0.4rem",
  background: "none",
  border: "none",
  borderRadius: "4px",
  cursor: "pointer",
  fontSize: "0.82rem",
  textAlign: "left",
  color: "#0F172A",
};

const mapBadge: React.CSSProperties = {
  fontSize: "0.7rem",
  padding: "0.05rem 0.35rem",
  borderRadius: "4px",
  background: "#DCFCE7",
  color: "#166534",
};

const hintStyle: React.CSSProperties = {
  fontSize: "0.8rem",
  marginTop: "0.4rem",
};

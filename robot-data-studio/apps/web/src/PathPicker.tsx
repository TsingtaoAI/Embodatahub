/**
 * 服务器路径选择器
 *
 * 输入框照旧可以手打 —— 但陌生目录的路径没人愿意手打, 所以配一个可点选的浏览面板。
 * 注意这是**服务器上的**路径: 浏览器弹不出原生文件夹对话框, 导入页那个"选择文件夹"
 * 是把本地文件上传上去, 对只想扫元信息的场景没意义。
 */

import { useState } from "react";
import DirectoryPickerDialog from "./DirectoryPickerDialog";
import type { Translation } from "./i18n";

interface Properties {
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
}: Properties) {
  const picker = copy.pathPicker;
  const host = variant === "host";
  const [open, setOpen] = useState(false);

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
          onChange={(event) => { onChange(event.target.value); }}
          style={host ? undefined : { ...inputStyle, flex: 1 }}
        />
        <button
          type="button"
          aria-expanded={open}
          onClick={() => { setOpen(true); }}
          className={host ? "path-picker-toggle" : undefined}
          style={host ? undefined : secondaryButton}
        >
          {picker.browse}
        </button>
      </div>

      {open && <DirectoryPickerDialog copy={copy} initialPath={value} onClose={() => { setOpen(false); }} onSelect={(selected) => { onChange(selected); setOpen(false); }} />}
    </div>
  );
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

const secondaryButton: React.CSSProperties = {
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

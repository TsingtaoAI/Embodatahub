/**
 * 修复收益排序页面
 *
 * findings 只带 (code, severity, message), 一屏 warn/error 看不出先修哪个。这一页把
 * 每条 code 的影响分级与修复成本摊开, 按「优先级 = 影响 × 严重度 × 占比 / 成本」排一行,
 * 未收录的规则单独列出来 —— 那既是要补的表, 也提醒排序本身不是权威。
 */

import { useQuery } from "@tanstack/react-query";
import { fetchBenefitReport, type BenefitRow, type TrainImpact } from "./api";
import type { Translation } from "./i18n";

const GRADE_COLORS: Record<TrainImpact, { background: string; color: string }> = {
  A: { background: "#FEE2E2", color: "#991B1B" },
  B: { background: "#FFEDD5", color: "#9A3412" },
  C: { background: "#E0F2FE", color: "#075985" },
  D: { background: "#F1F5F9", color: "#475569" },
};

interface Props {
  copy: Translation;
  projectId: string | null;
}

export default function BenefitPage({ copy, projectId }: Props) {
  const label = copy.benefit;
  const report = useQuery({
    queryKey: ["benefit", projectId],
    queryFn: () => fetchBenefitReport(projectId as string),
    enabled: Boolean(projectId),
  });

  if (!projectId) {
    return (
      <section className="scan-page" style={pageStyle}>
        <p style={{ color: "#94A3B8" }}>{label.noProject}</p>
      </section>
    );
  }

  const rows = report.data?.rows ?? [];
  const unknown = report.data?.unknown_codes ?? [];

  return (
    <section className="scan-page" style={pageStyle}>
      <div style={headerStyle}>
        <div>
          <h2 style={{ margin: 0, fontSize: "1.4rem" }}>{label.title}</h2>
          <p style={{ color: "#64748B", margin: "0.25rem 0 0" }}>{label.description}</p>
        </div>
        <button
          type="button"
          style={secondaryBtn}
          disabled={report.isFetching}
          onClick={() => report.refetch()}
        >
          {report.isFetching ? label.loading : label.refresh}
        </button>
      </div>

      {report.error && <div style={errorBox}>{(report.error as Error).message}</div>}

      {report.data && (
        <div style={statRow}>
          <Stat label={label.totalEpisodes} value={String(report.data.total_episodes)} />
          <Stat label={label.scoredEpisodes} value={String(report.data.scored_episodes)} />
        </div>
      )}

      {report.data && unknown.length > 0 && (
        <div style={noticeBox}>
          <div>{label.unknownHint(unknown.length)}</div>
          <code style={{ fontSize: "0.78rem", color: "#92400E" }}>{unknown.join(", ")}</code>
        </div>
      )}

      {report.data && rows.length === 0 ? (
        <p style={{ color: "#94A3B8" }}>{label.notRun}</p>
      ) : (
        rows.length > 0 && (
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.85rem" }}>
            <thead>
              <tr>
                {[
                  label.rank,
                  label.issue,
                  label.impact,
                  label.severity,
                  label.episodes,
                  label.prevalence,
                  label.cost,
                  label.fixability,
                  label.priority,
                  label.note,
                ].map((heading) => (
                  <th key={heading} style={thStyle}>
                    {heading}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row, index) => (
                <tr key={row.code}>
                  <td style={{ ...tdStyle, color: "#94A3B8" }}>{index + 1}</td>
                  <td style={tdStyle}>
                    <div style={{ fontWeight: 600 }}>{row.code}</div>
                    {!row.known && (
                      <span style={unknownBadge}>{label.unknown}</span>
                    )}
                    {row.sample_messages.length > 0 && (
                      <div style={sampleStyle} title={row.sample_messages.join("\n")}>
                        {row.sample_messages[0]}
                      </div>
                    )}
                  </td>
                  <td style={tdStyle}>
                    <span style={{ ...gradeBadge, ...GRADE_COLORS[row.train_impact] }}>
                      {row.train_impact}
                    </span>
                    <div style={gradeHint}>{label.grades[row.train_impact]}</div>
                  </td>
                  <td style={tdStyle}>
                    <SeverityBadge severity={row.severity} />
                  </td>
                  <td style={tdStyle}>
                    {row.affected_episodes}
                    <span style={{ color: "#94A3B8" }}> / {report.data?.total_episodes}</span>
                  </td>
                  <td style={tdStyle}>{(row.prevalence * 100).toFixed(0)}%</td>
                  <td style={tdStyle}>{row.repair_cost}</td>
                  <td style={tdStyle}>{label.fixabilities[row.fixability]}</td>
                  <td style={{ ...tdStyle, fontWeight: 700 }}>{row.priority.toFixed(1)}</td>
                  <td style={{ ...tdStyle, color: "#475569" }}>{row.note}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )
      )}
    </section>
  );
}

const SEVERITY_COLORS: Record<string, React.CSSProperties> = {
  critical: { background: "#FEE2E2", color: "#991B1B" },
  error: { background: "#FFE4E6", color: "#9F1239" },
  warn: { background: "#FEF3C7", color: "#92400E" },
  info: { background: "#F1F5F9", color: "#475569" },
};

function SeverityBadge({ severity }: { severity: BenefitRow["severity"] }) {
  return (
    <span style={{ ...gradeBadge, ...(SEVERITY_COLORS[severity] ?? SEVERITY_COLORS.info) }}>
      {severity}
    </span>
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

const headerStyle: React.CSSProperties = {
  display: "flex",
  justifyContent: "space-between",
  alignItems: "flex-start",
  gap: "1rem",
  marginBottom: "1.25rem",
};

const statRow: React.CSSProperties = {
  display: "flex",
  gap: "1.5rem",
  flexWrap: "wrap",
  marginBottom: "1rem",
  fontSize: "0.9rem",
};

const secondaryBtn: React.CSSProperties = {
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

const gradeHint: React.CSSProperties = {
  color: "#94A3B8",
  fontSize: "0.72rem",
  marginTop: "0.2rem",
};

const unknownBadge: React.CSSProperties = {
  ...gradeBadge,
  background: "#FEF3C7",
  color: "#92400E",
  marginTop: "0.2rem",
};

const sampleStyle: React.CSSProperties = {
  color: "#94A3B8",
  fontSize: "0.75rem",
  marginTop: "0.2rem",
  maxWidth: "22rem",
  overflow: "hidden",
  textOverflow: "ellipsis",
  whiteSpace: "nowrap",
};

const noticeBox: React.CSSProperties = {
  display: "flex",
  gap: "0.75rem",
  alignItems: "baseline",
  flexWrap: "wrap",
  marginBottom: "1rem",
  padding: "0.6rem 0.75rem",
  background: "#FFFBEB",
  border: "1px solid #FDE68A",
  borderRadius: "6px",
  color: "#92400E",
  fontSize: "0.85rem",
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

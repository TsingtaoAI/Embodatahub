import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import BenefitPage from "./BenefitPage";
import type { BenefitRow, BenefitReport } from "./api";
import { translations } from "./i18n";

const copy = translations.en;

function renderWithClient(ui: React.ReactElement) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

function stubFetch(body: unknown, status = 200) {
  const calls: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string | URL) => {
      calls.push(String(url));
      return {
        ok: status >= 200 && status < 300,
        status,
        statusText: "OK",
        json: async () => body,
      } as Response;
    }),
  );
  return calls;
}

function row(overrides: Partial<BenefitRow> = {}): BenefitRow {
  return {
    code: "non_finite_signal",
    train_impact: "A",
    fixability: "auto",
    repair_cost: 2,
    severity: "error",
    affected_episodes: 3,
    prevalence: 0.5,
    priority: 20,
    known: true,
    note: "NaN/Inf poisons the loss",
    sample_messages: ["nan at frame 4"],
    ...overrides,
  };
}

function report(overrides: Partial<BenefitReport> = {}): BenefitReport {
  return {
    total_episodes: 6,
    scored_episodes: 4,
    rows: [row()],
    unknown_codes: [],
    ...overrides,
  };
}

afterEach(() => {
  vi.unstubAllGlobals();
});

test("asks the project's benefit endpoint", async () => {
  const calls = stubFetch(report());
  renderWithClient(<BenefitPage copy={copy} projectId="proj-1" />);

  await waitFor(() => { expect(calls).toHaveLength(1); });
  expect(calls[0]).toContain("/api/projects/proj-1/benefit");
});

test("prompts for a dataset instead of querying without a project", () => {
  const calls = stubFetch(report());
  renderWithClient(<BenefitPage copy={copy} projectId={null} />);

  expect(screen.getByText(copy.benefit.noProject)).toBeInTheDocument();
  expect(calls).toHaveLength(0);
});

test("renders impact, cost and note for each ranked row", async () => {
  stubFetch(report());
  renderWithClient(<BenefitPage copy={copy} projectId="proj-1" />);

  await screen.findByText("non_finite_signal");
  const table = screen.getByRole("table");
  expect(within(table).getByText("A")).toBeInTheDocument();
  expect(within(table).getByText(copy.benefit.grades.A)).toBeInTheDocument();
  expect(within(table).getByText("NaN/Inf poisons the loss")).toBeInTheDocument();
  expect(within(table).getByText("20.0")).toBeInTheDocument();
  // 涉及集数带上总数, 单看「3」分不出是 3/6 还是 3/3。
  expect(within(table).getByText((_, node) => node?.textContent === "3 / 6")).toBeInTheDocument();
});

test("surfaces unlisted rule codes instead of hiding them", async () => {
  stubFetch(
    report({
      rows: [row({ code: "brand_new_check", known: false, train_impact: "C" })],
      unknown_codes: ["brand_new_check"],
    }),
  );
  renderWithClient(<BenefitPage copy={copy} projectId="proj-1" />);

  // 表格行里一次, 抬头的「缺表规则」清单里再一次 —— 两处都该出现。
  await waitFor(() => { expect(screen.getAllByText("brand_new_check")).toHaveLength(2); });
  expect(screen.getByText(copy.benefit.unknownHint(1))).toBeInTheDocument();
  expect(screen.getByText(copy.benefit.unknown)).toBeInTheDocument();
});

test("explains that nothing was scored rather than showing an empty table", async () => {
  stubFetch(report({ rows: [], scored_episodes: 0 }));
  renderWithClient(<BenefitPage copy={copy} projectId="proj-1" />);

  await screen.findByText(copy.benefit.notRun);
  expect(screen.queryByRole("table")).not.toBeInTheDocument();
});

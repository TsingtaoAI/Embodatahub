import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test, vi } from "vitest";

import TrainingPage from "./TrainingPage";
import type { GpuInfo, TrainingConfigInfo, TrainingJob } from "./api";
import { translations } from "./i18n";

const copy = translations.en;
const label = copy.training;

function renderWithClient(ui: React.ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

interface Route { status?: number; body?: unknown }

/** 按 `METHOD /path` 路由, 记下每次调用的请求体 —— 断言「发出去的是什么」比断言画面更硬。 */
function stubApi(routes: Record<string, Route>) {
  const calls: { key: string; body: unknown }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string | URL, init?: RequestInit) => {
      const path = String(url).split("?")[0];
      const key = `${(init?.method ?? "GET").toUpperCase()} ${path}`;
      calls.push({ key, body: init?.body ? JSON.parse(String(init.body)) : undefined });
      const route = routes[key];
      const status = route?.status ?? (route ? 200 : 404);
      return {
        ok: status >= 200 && status < 300,
        status,
        statusText: "OK",
        json: async () => route?.body ?? { detail: `no route for ${key}` },
      } as Response;
    }),
  );
  return calls;
}

const FREE_GPU: GpuInfo = {
  index: 1,
  uuid: "GPU-bbbb",
  name: "NVIDIA GeForce RTX 5090",
  memory_total_mb: 32_607,
  memory_used_mb: 3012,
  memory_free_mb: 29_595,
  utilization: 0,
  processes: [],
  reserved_by: null,
  eligible: true,
  reason: null,
};

const BLOCKED_GPU: GpuInfo = {
  index: 0,
  uuid: "GPU-aaaa",
  name: "NVIDIA GeForce RTX 5090",
  memory_total_mb: 32_607,
  memory_used_mb: 9564,
  memory_free_mb: 22_546,
  utilization: 3,
  processes: ["/data/isaac-env/bin/python3", "python"],
  reserved_by: null,
  eligible: false,
  reason: "空闲显存 22546 MiB 低于门槛 24000 MiB；卡上有 veyforge(6378 MiB)",
};

const CONFIGS: TrainingConfigInfo[] = [
  { config_id: "robotwin_local_lora50", path: "/repo/configs/vla/robotwin/robotwin_local_lora50.yaml" },
];

function job(overrides: Partial<TrainingJob> = {}): TrainingJob {
  return {
    id: "abc123",
    spec: {
      config_id: "robotwin_local_lora50",
      run_name: "rds_smoke",
      gpu_indexes: [1, 2],
      max_steps: 20,
      resume_from: null,
    },
    project_ids: [],
    state: "pending",
    run_dir: "/data/mashideng/lbvla_out/rds_abc123",
    pid: null,
    pgid: null,
    boot_id: null,
    exit_code: null,
    log_offset: 0,
    last_step: null,
    last_loss: null,
    checkpoints: [],
    error: null,
    created_at: "2026-09-26T00:00:00Z",
    updated_at: "2026-09-26T00:00:00Z",
    ...overrides,
  };
}

function baseRoutes(overrides: Record<string, Route> = {}) {
  return {
    "GET /api/training/gpus": { body: [FREE_GPU, BLOCKED_GPU] },
    "GET /api/training/configs": { body: CONFIGS },
    "GET /api/training/jobs": { body: [] },
    ...overrides,
  };
}

afterEach(() => {
  vi.unstubAllGlobals();
});

test("lists every GPU and says why the blocked ones cannot be used", async () => {
  stubApi(baseRoutes());

  renderWithClient(<TrainingPage copy={copy} projectId={null} />);

  expect(await screen.findByText("GPU1")).toBeInTheDocument();
  expect(screen.getByText("GPU0")).toBeInTheDocument();
  expect(screen.getByText("29595 / 32607 MiB free")).toBeInTheDocument();
  // 不合格的卡也要出现, 并且必须带上原因 —— 否则用户只会觉得卡不见了。
  expect(screen.getByText("not usable")).toBeInTheDocument();
  expect(screen.getByText("available")).toBeInTheDocument();
  expect(
    screen.getByText("空闲显存 22546 MiB 低于门槛 24000 MiB；卡上有 veyforge(6378 MiB)"),
  ).toBeInTheDocument();
});

test("offers the whitelisted training configs", async () => {
  stubApi(baseRoutes());

  renderWithClient(<TrainingPage copy={copy} projectId={null} />);

  expect(await screen.findByRole("option", { name: "robotwin_local_lora50" })).toBeInTheDocument();
});

test("says so when there is no training job yet", async () => {
  stubApi(baseRoutes());

  renderWithClient(<TrainingPage copy={copy} projectId={null} />);

  expect(await screen.findByText(label.jobsEmpty)).toBeInTheDocument();
});

test("submits the job with the config, run name and step budget", async () => {
  const user = userEvent.setup();
  const calls = stubApi(baseRoutes({ "POST /api/training/jobs": { status: 201, body: job() } }));

  renderWithClient(<TrainingPage copy={copy} projectId={null} />);
  await user.type(await screen.findByLabelText(label.runName), "rds_smoke");
  await user.click(screen.getByRole("button", { name: label.submit }));

  await waitFor(() =>
    { expect(calls.some((call) => call.key === "POST /api/training/jobs")).toBe(true); },
  );
  const posted = calls.find((call) => call.key === "POST /api/training/jobs");
  expect(posted?.body).toEqual({
    config_id: "robotwin_local_lora50",
    run_name: "rds_smoke",
    gpu_count: 1,
    max_steps: 20,
  });
});

test("records the open project as lineage on the job", async () => {
  const user = userEvent.setup();
  const calls = stubApi(baseRoutes({ "POST /api/training/jobs": { status: 201, body: job() } }));

  renderWithClient(<TrainingPage copy={copy} projectId="proj-77" />);
  await user.type(await screen.findByLabelText(label.runName), "rds_smoke");
  await user.click(screen.getByRole("button", { name: label.submit }));

  await waitFor(() => {
    const posted = calls.find((call) => call.key === "POST /api/training/jobs");
    expect(posted?.body).toMatchObject({ project_ids: ["proj-77"] });
  });
});

test("keeps submit disabled until a run name is typed", async () => {
  stubApi(baseRoutes());

  renderWithClient(<TrainingPage copy={copy} projectId={null} />);

  expect(await screen.findByRole("button", { name: label.submit })).toBeDisabled();
});

test("surfaces the backend's conflict message instead of a generic failure", async () => {
  const user = userEvent.setup();
  stubApi(
    baseRoutes({
      "POST /api/training/jobs": {
        status: 409,
        body: { detail: "已有训练任务在进行中: abc123(running)" },
      },
    }),
  );

  renderWithClient(<TrainingPage copy={copy} projectId={null} />);
  await user.type(await screen.findByLabelText(label.runName), "rds_smoke");
  await user.click(screen.getByRole("button", { name: label.submit }));

  expect(await screen.findByText("已有训练任务在进行中: abc123(running)")).toBeInTheDocument();
});

test("renders a job with its state, GPUs and step progress", async () => {
  stubApi(
    baseRoutes({
      "GET /api/training/jobs": {
        body: [job({ state: "running", last_step: 7, pid: 4242 })],
      },
    }),
  );

  renderWithClient(<TrainingPage copy={copy} projectId={null} />);

  expect(await screen.findByText("rds_smoke")).toBeInTheDocument();
  expect(screen.getByText(label.state.running)).toBeInTheDocument();
  expect(screen.getByText("1, 2")).toBeInTheDocument();
  expect(screen.getByText("7")).toBeInTheDocument();
});

test("shows a finished job's error", async () => {
  stubApi(
    baseRoutes({
      "GET /api/training/jobs": {
        body: [job({ state: "failed", error: "启动失败: bash: run.sh: No such file" })],
      },
    }),
  );

  renderWithClient(<TrainingPage copy={copy} projectId={null} />);

  expect(await screen.findByText("启动失败: bash: run.sh: No such file")).toBeInTheDocument();
});

test("stop is offered only while the job is still active", async () => {
  stubApi(baseRoutes({ "GET /api/training/jobs": { body: [job({ state: "running" })] } }));

  renderWithClient(<TrainingPage copy={copy} projectId={null} />);

  expect(await screen.findByRole("button", { name: label.stop })).toBeEnabled();
  expect(screen.getByRole("button", { name: label.remove })).toBeDisabled();
});

test("a finished job can be deleted but not stopped", async () => {
  stubApi(baseRoutes({ "GET /api/training/jobs": { body: [job({ state: "succeeded" })] } }));

  renderWithClient(<TrainingPage copy={copy} projectId={null} />);

  expect(await screen.findByRole("button", { name: label.stop })).toBeDisabled();
  expect(screen.getByRole("button", { name: label.remove })).toBeEnabled();
});

test("stopping posts to the stop endpoint", async () => {
  const user = userEvent.setup();
  const calls = stubApi(
    baseRoutes({
      "GET /api/training/jobs": { body: [job({ state: "running" })] },
      "POST /api/training/jobs/abc123/stop": { body: job({ state: "stopped" }) },
    }),
  );

  renderWithClient(<TrainingPage copy={copy} projectId={null} />);
  await user.click(await screen.findByRole("button", { name: label.stop }));

  await waitFor(() =>
    { expect(calls.some((call) => call.key === "POST /api/training/jobs/abc123/stop")).toBe(true); },
  );
});

test("deleting a finished job issues a DELETE", async () => {
  const user = userEvent.setup();
  const calls = stubApi(
    baseRoutes({
      "GET /api/training/jobs": { body: [job({ state: "failed" })] },
      "DELETE /api/training/jobs/abc123": { status: 204 },
    }),
  );

  renderWithClient(<TrainingPage copy={copy} projectId={null} />);
  await user.click(await screen.findByRole("button", { name: label.remove }));

  await waitFor(() =>
    { expect(calls.some((call) => call.key === "DELETE /api/training/jobs/abc123")).toBe(true); },
  );
});

test("shows the job log on demand", async () => {
  const user = userEvent.setup();
  stubApi(
    baseRoutes({
      "GET /api/training/jobs": { body: [job({ state: "running" })] },
      "GET /api/training/jobs/abc123/logs": {
        body: { text: "step 3 loss 0.812\n", offset: 18 },
      },
    }),
  );

  renderWithClient(<TrainingPage copy={copy} projectId={null} />);
  await user.click(await screen.findByRole("button", { name: label.logsShow }));

  expect(await screen.findByText(/step 3 loss 0\.812/)).toBeInTheDocument();
});

test("says the log is empty rather than showing a blank box", async () => {
  const user = userEvent.setup();
  stubApi(
    baseRoutes({
      "GET /api/training/jobs": { body: [job()] },
      "GET /api/training/jobs/abc123/logs": { body: { text: "", offset: 0 } },
    }),
  );

  renderWithClient(<TrainingPage copy={copy} projectId={null} />);
  await user.click(await screen.findByRole("button", { name: label.logsShow }));

  expect(await screen.findByText(label.logsEmpty)).toBeInTheDocument();
});

test("reports nvidia-smi being unavailable instead of an empty GPU list", async () => {
  stubApi(
    baseRoutes({
      "GET /api/training/gpus": { status: 502, body: { detail: "nvidia-smi 跑不起来" } },
    }),
  );

  renderWithClient(<TrainingPage copy={copy} projectId={null} />);

  expect(await screen.findByText(label.gpuUnavailable)).toBeInTheDocument();
});

test("the English and Chinese training copy stay in step", () => {
  const paths = (value: unknown, prefix = ""): string[] =>
    value && typeof value === "object" && !Array.isArray(value)
      ? Object.entries(value as Record<string, unknown>).flatMap(([key, child]) =>
          paths(child, prefix ? `${prefix}.${key}` : key),
        )
      : [prefix];

  expect(paths(translations.en.training).sort()).toEqual(paths(translations.zh.training).sort());
  expect(translations.en.topbar.training).toBe("Model training");
  expect(translations.zh.topbar.training).toBe("模型训练");
});

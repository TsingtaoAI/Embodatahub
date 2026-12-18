import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import PathPicker from "./PathPicker";
import type { FsListing } from "./api";
import { translations } from "./i18n";

const copy = translations.en;

function renderPicker(value: string) {
  const onChange = vi.fn();
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={client}>
      <PathPicker copy={copy} label="Root path" value={value} onChange={onChange} />
    </QueryClientProvider>,
  );
  return onChange;
}

function listing(overrides: Partial<FsListing> = {}): FsListing {
  return { path: "/samples", parent: "/", entries: [], truncated: false, ...overrides };
}

function stubFetch(responses: { status?: number; body: unknown }[]) {
  const calls: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string | URL) => {
      calls.push(String(url));
      const next = responses.shift();
      if (!next) throw new Error(`Unexpected fetch call: ${url}`);
      const status = next.status ?? 200;
      return {
        ok: status >= 200 && status < 300,
        status,
        statusText: status >= 400 ? "Not Found" : "OK",
        json: async () => next.body,
      } as Response;
    }),
  );
  return calls;
}

beforeEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

test("browsing lists entries, walks into a folder and adopts it as the path", async () => {
  const user = userEvent.setup();
  const calls = stubFetch([
    {
      body: listing({
        entries: [
          { name: "alpha", path: "/samples/alpha", kind: "dir", size_bytes: 0, has_fieldmap: false },
          {
            name: "mapped.hdf5",
            path: "/samples/mapped.hdf5",
            kind: "hdf5",
            size_bytes: 2048,
            has_fieldmap: true,
          },
        ],
      }),
    },
    { body: listing({ path: "/samples/alpha", parent: "/samples", entries: [] }) },
  ]);
  const onChange = renderPicker("");

  await user.click(screen.getByRole("button", { name: copy.pathPicker.browse }));

  // 空路径要交给后端落到 samples 目录 —— 前端自己猜 "/" 对用户没有价值。
  await waitFor(() => { expect(calls).toHaveLength(1); });
  expect(calls[0]).toBe("/api/fs/list");
  expect(await screen.findByText(/alpha/)).toBeInTheDocument();
  // 已有映射的 HDF5 要一眼看得出来, 免得用户跑去配第二遍。
  expect(screen.getByText(copy.pathPicker.hasFieldmap)).toBeInTheDocument();

  await user.click(screen.getByRole("button", { name: /alpha/ }));

  await waitFor(() => { expect(calls).toHaveLength(2); });
  expect(calls[1]).toBe(`/api/fs/list?path=${encodeURIComponent("/samples/alpha")}`);
  expect(await screen.findByText(copy.pathPicker.empty)).toBeInTheDocument();
  // 逛到别的目录不等于选中: 输入框必须等到用户点「选此目录」才改。
  expect(onChange).not.toHaveBeenCalled();

  await user.click(screen.getByRole("button", { name: copy.pathPicker.choose }));
  expect(onChange).toHaveBeenCalledWith("/samples/alpha");
  expect(screen.queryByText(copy.pathPicker.empty)).not.toBeInTheDocument();
});

test("clicking an HDF5 file selects it without a second confirmation", async () => {
  const user = userEvent.setup();
  stubFetch([
    {
      body: listing({
        entries: [
          {
            name: "traj_000.hdf5",
            path: "/samples/private_arm/traj_000.hdf5",
            kind: "hdf5",
            size_bytes: 512,
            has_fieldmap: false,
          },
        ],
      }),
    },
  ]);
  const onChange = renderPicker("");

  await user.click(screen.getByRole("button", { name: copy.pathPicker.browse }));
  await user.click(await screen.findByRole("button", { name: /traj_000/ }));

  expect(onChange).toHaveBeenCalledWith("/samples/private_arm/traj_000.hdf5");
  // 文件本身就是可用的数据集根, 选完就收工。
  expect(screen.queryByText(copy.pathPicker.empty)).not.toBeInTheDocument();
});

test("the panel opens at the typed path and can walk back up via the breadcrumb", async () => {
  const user = userEvent.setup();
  const calls = stubFetch([
    {
      body: listing({
        path: "/data/private_arm/run_1",
        parent: "/data/private_arm",
        entries: [],
      }),
    },
    {
      body: listing({
        path: "/data/private_arm",
        parent: "/data",
        entries: [
          { name: "run_1", path: "/data/private_arm/run_1", kind: "dir", size_bytes: 0, has_fieldmap: false },
        ],
      }),
    },
  ]);
  renderPicker("/data/private_arm/run_1");

  await user.click(screen.getByRole("button", { name: copy.pathPicker.browse }));
  await waitFor(() => { expect(calls).toHaveLength(1); });
  expect(calls[0]).toBe(`/api/fs/list?path=${encodeURIComponent("/data/private_arm/run_1")}`);

  await user.click(await screen.findByRole("button", { name: copy.pathPicker.up }));

  await waitFor(() => { expect(calls).toHaveLength(2); });
  expect(calls[1]).toBe(`/api/fs/list?path=${encodeURIComponent("/data/private_arm")}`);
  expect(await screen.findByText(/run_1/)).toBeInTheDocument();
});

test("a failed listing surfaces the backend message instead of an empty panel", async () => {
  const user = userEvent.setup();
  stubFetch([{ status: 404, body: { detail: "Path does not exist: /nope" } }]);
  renderPicker("/nope");

  await user.click(screen.getByRole("button", { name: copy.pathPicker.browse }));

  expect(await screen.findByText("Path does not exist: /nope")).toBeInTheDocument();
});

test("a sandbox rejection reads as a permission problem, not a missing directory", async () => {
  const user = userEvent.setup();
  stubFetch([
    { status: 403, body: { detail: "Path is outside the browsable roots: /etc (allowed: /data)" } },
  ]);
  renderPicker("/etc");

  await user.click(screen.getByRole("button", { name: copy.pathPicker.browse }));

  expect(await screen.findByText(/outside the browsable roots/)).toBeInTheDocument();
});

test("host variant drops the inline control styles so the host CSS can win", () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const { container } = render(
    <QueryClientProvider client={client}>
      <PathPicker copy={copy} label="Dataset path" value="" variant="host" onChange={vi.fn()} />
    </QueryClientProvider>,
  );

  // 导入页的 .import-bar 已经有一整套原生控件样式, 内联样式会盖住它 —— 所以这里必须留空。
  const input = screen.getByLabelText("Dataset path");
  expect(input.getAttribute("style")).toBeNull();
  expect(container.querySelector(".path-picker")).not.toBeNull();
  expect(container.querySelector(".path-picker-row")).not.toBeNull();
  expect(screen.getByRole("button", { name: copy.pathPicker.browse }).className).toBe(
    "path-picker-toggle",
  );
});

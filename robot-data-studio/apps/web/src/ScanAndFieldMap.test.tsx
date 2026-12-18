import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import FieldMapPage from "./FieldMapPage";
import ScanPage, { toCsv } from "./ScanPage";
import type { HDF5Structure, ScannedDataset } from "./api";
import { translations } from "./i18n";

const copy = translations.en;

function renderWithClient(ui: React.ReactElement) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

interface StubbedResponse { status?: number; body: unknown }

function stubFetchSequence(responses: StubbedResponse[]) {
  const calls: { url: string; init?: RequestInit }[] = [];
  const fetchMock = vi.fn(async (url: string | URL, init?: RequestInit) => {
    calls.push({ url: String(url), init });
    const next = responses.shift();
    if (!next) throw new Error(`Unexpected fetch call: ${url}`);
    const status = next.status ?? 200;
    return {
      ok: status >= 200 && status < 300,
      status,
      statusText: status >= 400 ? "Not Found" : "OK",
      json: async () => next.body,
    } as Response;
  });
  vi.stubGlobal("fetch", fetchMock);
  return calls;
}

function datasetRow(overrides: Partial<ScannedDataset> = {}): ScannedDataset {
  return {
    path: "/data/robot/act_a",
    name: "act_a",
    kind: "dataset",
    format: "act_hdf5",
    format_label: "ACT HDF5",
    size_bytes: 2048,
    total_episodes: 3,
    total_frames: 15,
    fps: 30,
    duration_seconds: 0.5,
    video_keys: [],
    scalar_keys: ["action"],
    robot_type: "unknown",
    has_fieldmap: false,
    error: null,
    ...overrides,
  };
}

function scanBody(rows: ScannedDataset[], overrides: Record<string, unknown> = {}) {
  return {
    root: "/data/robot",
    scanned_at: "2026-09-22 12:00:00",
    total_size_bytes: rows.reduce((sum, row) => sum + row.size_bytes, 0),
    dataset_count: rows.filter((row) => row.kind === "dataset").length,
    unmapped_count: rows.filter((row) => row.kind !== "dataset").length,
    truncated: false,
    datasets: rows,
    ...overrides,
  };
}

const SUGGESTED_STRUCTURE: HDF5Structure = {
  path: "/data/private_arm",
  inspected_file: "/data/private_arm/traj_001.hdf5",
  file_count: 2,
  truncated: false,
  nodes: [
    { path: "actions", kind: "group", shape: null, dtype: null, attrs: {} },
    { path: "actions/cmd", kind: "dataset", shape: [5, 7], dtype: "float32", attrs: {} },
    {
      path: "robot/joint_position",
      kind: "dataset",
      shape: [5, 7],
      dtype: "float32",
      attrs: {},
    },
  ],
  suggestions: { action: "actions/cmd", state: "robot/joint_position", timestamp: null, image: null },
  suggested_fieldmap: {
    version: 1,
    episode_glob: "**/*.hdf5",
    episode_group: null,
    action_dataset: "actions/cmd",
    state_dataset: "robot/joint_position",
    timestamp_dataset: null,
    image_dataset: null,
    fps: 25,
    robot_type: "unknown",
  },
  fieldmap_path: "/data/private_arm/fieldmap.json",
  existing_fieldmap: null,
};

beforeEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

test("toCsv quotes cells containing commas and quotes", () => {
  const csv = toCsv([
    datasetRow({ name: 'odd,name "quoted"', path: "/data/robot/odd,name" }),
  ]);
  const lines = csv.split("\n");

  expect(lines[0]).toBe(
    "name,path,kind,format,size_bytes,total_episodes,total_frames,fps,duration_seconds,cameras",
  );
  expect(lines[1]).toContain('"odd,name ""quoted"""');
  expect(lines[1]).toContain('"/data/robot/odd,name"');
});

test("scan lists datasets and unmapped HDF5 side by side with a CSV export", async () => {
  const user = userEvent.setup();
  stubFetchSequence([
    {
      body: scanBody([
        datasetRow(),
        datasetRow({
          path: "/data/robot/legacy",
          name: "legacy",
          kind: "unmapped_hdf5",
          format: null,
          format_label: null,
          total_episodes: null,
          total_frames: null,
          fps: null,
          duration_seconds: null,
          error: "UnsupportedDatasetFormat: no adapter",
        }),
      ]),
    },
  ]);

  const onOpenFieldMap = vi.fn();
  renderWithClient(
    <ScanPage copy={copy} onOpenFieldMap={onOpenFieldMap} onImportDataset={vi.fn()} />,
  );

  fireEvent.change(screen.getByLabelText(copy.scan.rootPath), {
    target: { value: "/data/robot" },
  });
  await user.click(screen.getByRole("button", { name: copy.scan.runScan }));

  expect(await screen.findByText("act_a")).toBeInTheDocument();
  expect(screen.getByText("legacy")).toBeInTheDocument();
  // 认不出的那行必须引导去配字段映射, 而不是躺在那儿当死数据。
  expect(screen.getByText(copy.scan.unmappedHint)).toBeInTheDocument();

  await user.click(screen.getByRole("button", { name: copy.scan.configureFieldMap }));
  expect(onOpenFieldMap).toHaveBeenCalledWith("/data/robot/legacy");
});

test("scan imports a recognised dataset straight from its row", async () => {
  const user = userEvent.setup();
  stubFetchSequence([{ body: scanBody([datasetRow()]) }]);
  const onImportDataset = vi.fn();

  renderWithClient(
    <ScanPage copy={copy} onOpenFieldMap={vi.fn()} onImportDataset={onImportDataset} />,
  );

  fireEvent.change(screen.getByLabelText(copy.scan.rootPath), {
    target: { value: "/data/robot" },
  });
  await user.click(screen.getByRole("button", { name: copy.scan.runScan }));
  await user.click(await screen.findByRole("button", { name: copy.scan.importDataset }));

  expect(onImportDataset).toHaveBeenCalledWith("/data/robot/act_a");
});

test("scan export writes a UTF-8 BOM so Excel keeps Chinese headers readable", async () => {
  const user = userEvent.setup();
  const rows = [datasetRow()];
  stubFetchSequence([{ body: scanBody(rows) }]);

  const blobs: Blob[] = [];
  const createObjectURL = vi.fn((blob: Blob) => {
    blobs.push(blob);
    return "blob:scan";
  });
  Object.defineProperty(URL, "createObjectURL", { configurable: true, value: createObjectURL });
  Object.defineProperty(URL, "revokeObjectURL", { configurable: true, value: vi.fn() });
  const click = vi
    .spyOn(HTMLAnchorElement.prototype, "click")
    .mockImplementation(() => {});

  renderWithClient(
    <ScanPage copy={copy} onOpenFieldMap={vi.fn()} onImportDataset={vi.fn()} />,
  );
  fireEvent.change(screen.getByLabelText(copy.scan.rootPath), {
    target: { value: "/data/robot" },
  });
  await user.click(screen.getByRole("button", { name: copy.scan.runScan }));
  await user.click(await screen.findByRole("button", { name: copy.scan.exportCsv }));

  expect(createObjectURL).toHaveBeenCalledTimes(1);
  expect(blobs[0].type).toBe("text/csv;charset=utf-8");
  expect(blobs[0].size).toBe(new TextEncoder().encode(`﻿${toCsv(rows)}`).length);
  expect(click).toHaveBeenCalled();
});

test("field map page prefills the form from the backend suggestion", async () => {
  const user = userEvent.setup();
  stubFetchSequence([
    { body: SUGGESTED_STRUCTURE },
    { status: 404, body: { detail: "No field map" } },
  ]);

  renderWithClient(<FieldMapPage copy={copy} onImportDataset={vi.fn()} />);

  fireEvent.change(screen.getByLabelText(copy.fieldMap.pathLabel), {
    target: { value: "/data/private_arm" },
  });
  await user.click(screen.getByRole("button", { name: copy.fieldMap.inspect }));

  await waitFor(() =>
    { expect(screen.getByLabelText(copy.fieldMap.actionDataset)).toHaveValue("actions/cmd"); },
  );
  expect(screen.getByLabelText(`${copy.fieldMap.stateDataset} (${copy.fieldMap.optional})`)).toHaveValue(
    "robot/joint_position",
  );
  expect(screen.getByLabelText(copy.fieldMap.episodeGlob)).toHaveValue("**/*.hdf5");
  expect(screen.getByText(copy.fieldMap.fileCount(2))).toBeInTheDocument();
  // 结构里 group 和 dataset 都要列出来, 用户才有得选。
  const structure = within(screen.getByLabelText(copy.fieldMap.structure));
  expect(structure.getByText("actions/cmd")).toBeInTheDocument();
  expect(structure.getByText("robot/joint_position")).toBeInTheDocument();
});

test("an existing field map wins over the fresh suggestion", async () => {
  const user = userEvent.setup();
  stubFetchSequence([
    { body: SUGGESTED_STRUCTURE },
    {
      body: {
        ...SUGGESTED_STRUCTURE.suggested_fieldmap,
        action_dataset: "actions/cmd",
        fps: 12.5,
        robot_type: "private_arm",
      },
    },
  ]);

  renderWithClient(<FieldMapPage copy={copy} onImportDataset={vi.fn()} />);
  fireEvent.change(screen.getByLabelText(copy.fieldMap.pathLabel), {
    target: { value: "/data/private_arm" },
  });
  await user.click(screen.getByRole("button", { name: copy.fieldMap.inspect }));

  await waitFor(() => { expect(screen.getByLabelText(copy.fieldMap.fps)).toHaveValue(12.5); });
  expect(screen.getByLabelText(copy.fieldMap.robotType)).toHaveValue("private_arm");
});

test("saving a glob-layout mapping clears episode_group and offers the import", async () => {
  const user = userEvent.setup();
  const calls = stubFetchSequence([
    { body: SUGGESTED_STRUCTURE },
    { status: 404, body: { detail: "No field map" } },
    { body: { fieldmap_path: "/data/private_arm/fieldmap.json", episode_count: 2 } },
  ]);
  const onImportDataset = vi.fn();

  renderWithClient(<FieldMapPage copy={copy} onImportDataset={onImportDataset} />);
  fireEvent.change(screen.getByLabelText(copy.fieldMap.pathLabel), {
    target: { value: "/data/private_arm" },
  });
  await user.click(screen.getByRole("button", { name: copy.fieldMap.inspect }));
  await waitFor(() =>
    { expect(screen.getByLabelText(copy.fieldMap.actionDataset)).toHaveValue("actions/cmd"); },
  );

  await user.click(screen.getByRole("button", { name: copy.fieldMap.save }));

  expect(await screen.findByText(copy.fieldMap.saved(2))).toBeInTheDocument();
  const put = calls[2];
  expect(put.url).toBe("/api/datasets/fieldmap");
  expect(put.init?.method).toBe("PUT");
  const payload = JSON.parse(String(put.init?.body));
  expect(payload.path).toBe("/data/private_arm");
  expect(payload.mapping.action_dataset).toBe("actions/cmd");
  expect(payload.mapping.episode_group).toBeNull();
  expect(payload.mapping.episode_glob).toBe("**/*.hdf5");

  await user.click(screen.getByRole("button", { name: copy.fieldMap.importDataset }));
  expect(onImportDataset).toHaveBeenCalledWith("/data/private_arm");
});

test("switching to the group layout sends the group pattern instead of the glob", async () => {
  const user = userEvent.setup();
  const grouped: HDF5Structure = {
    ...SUGGESTED_STRUCTURE,
    file_count: 1,
    suggested_fieldmap: {
      ...SUGGESTED_STRUCTURE.suggested_fieldmap,
      episode_group: "data/demo_*",
      action_dataset: "actions",
      state_dataset: "obs/qpos",
    },
  };
  const calls = stubFetchSequence([
    { body: grouped },
    { status: 404, body: { detail: "No field map" } },
    { body: { fieldmap_path: "/data/private_arm/grouped.hdf5.fieldmap.json", episode_count: 3 } },
  ]);

  renderWithClient(<FieldMapPage copy={copy} onImportDataset={vi.fn()} />);
  fireEvent.change(screen.getByLabelText(copy.fieldMap.pathLabel), {
    target: { value: "/data/private_arm/grouped.hdf5" },
  });
  await user.click(screen.getByRole("button", { name: copy.fieldMap.inspect }));

  // 后端建议带 group 时, 表单应当直接切到「一文件多集」而不是让用户自己再点一次。
  await waitFor(() =>
    { expect(screen.getByLabelText(copy.fieldMap.episodeGroup)).toHaveValue("data/demo_*"); },
  );

  await user.click(screen.getByRole("button", { name: copy.fieldMap.save }));

  await waitFor(() => { expect(calls).toHaveLength(3); });
  const payload = JSON.parse(String(calls[2].init?.body));
  expect(payload.mapping.episode_group).toBe("data/demo_*");
});

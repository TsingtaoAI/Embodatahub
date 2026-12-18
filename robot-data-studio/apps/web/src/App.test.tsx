import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, test, vi } from "vitest";

import App from "./App";
import type { EpisodeReview } from "./api";

vi.mock("@rerun-io/web-viewer", () => ({
  WebViewer: class {
    start = vi.fn();
    stop = vi.fn();
    on = vi.fn(() => vi.fn());
    set_active_timeline = vi.fn();
    set_playing = vi.fn();
    get_playing = vi.fn(() => false);
    get_current_time = vi.fn(() => 0);
    set_current_time = vi.fn();
    get_time_range = vi.fn(() => ({ min: 0, max: 10_000_000_000 }));
  },
}));

function installMemoryStorage() {
  const values = new Map<string, string>();
  Object.defineProperty(globalThis, "localStorage", {
    configurable: true,
    value: {
      clear: () => { values.clear(); },
      getItem: (key: string) => values.get(key) ?? null,
      removeItem: (key: string) => values.delete(key),
      setItem: (key: string, value: string) => values.set(key, value),
    },
  });
}

function renderApp() {
  // App 挂载时会无条件拉 /api/formats 和 /api/dataset-paths(datasetPathsQuery 没有 enabled)。
  // 后者只是导入页的下拉列表,和被测流程无关,却会白吃掉 mock 队列里的一格,让整套用例错位。
  // 这里预置进 query cache(配合 staleTime 60s 不会重取),队列就只剩用例真正关心的请求。
  const queryClient = new QueryClient();
  queryClient.setQueryData(["dataset-paths"], []);
  // 导入之后归档面板与归档徽标各会拉一次(/archive 与 /missions)。它们同样和被测流程无关,
  // 但 queryKey 里带着导入后才知道的 projectId, 没法像 dataset-paths 那样直接塞缓存 ——
  // 改用 query defaults: 键前缀匹配上就生效, 给一份空数据 + staleTime 无限, 永远不去打 mock 队列。
  queryClient.setQueryDefaults(["archive"], {
    staleTime: Infinity,
    initialData: {
      mission_uuid: null,
      dataset_name: "",
      items: [],
      summary: { archived: 0, failed: 0, passed: 0 },
    },
  });
  queryClient.setQueryDefaults(["missions"], {
    staleTime: Infinity,
    initialData: { project_uuid: null, missions: [] },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <App />
    </QueryClientProvider>,
  );
}

test("episode list fills the remaining sidebar height instead of ending early", async () => {
  // @ts-ignore Vitest runs in Node; the app tsconfig intentionally does not include Node ambient types.
  const { readFileSync } = await import("node:fs");
  const stylesCss = readFileSync("src/styles.css", "utf8");

  expect(stylesCss).toContain("contain: size;");
  expect(stylesCss).toContain("display: grid;");
  expect(stylesCss).toContain("grid-template-rows: 58px minmax(0, 1fr)");
  expect(stylesCss).toContain(".episode-list { min-height: 0; overflow: auto;");
  expect(stylesCss).not.toContain(".episode-list { height: 620px;");
  expect(stylesCss).toContain("flex-direction: column;");
  expect(stylesCss).toContain(
    ".viewer-stage { flex: 0 0 auto; min-height: 0; height: clamp(530px, 72vh, 900px);",
  );
  expect(stylesCss).toContain("margin-top: auto;");
});

async function importDatasetForTest(user: ReturnType<typeof userEvent.setup>, path = "/tmp/pusht") {
  // 导入表单只在「导入 dataset」这一页上；有的用例先去了 VLM 页，所以这里先切回来。
  await user.click(screen.getByRole("tab", { name: "Import dataset" }));
  fireEvent.change(screen.getByLabelText("Dataset path"), { target: { value: path } });
  await user.click(screen.getByRole("button", { name: "Import dataset" }));
}

async function clearDefaultSidebarFilters(user: ReturnType<typeof userEvent.setup>) {
  const sidebar = document.querySelector(".sidebar-tools");
  if (!sidebar) throw new Error("Sidebar filters are not rendered");
  const filters = within(sidebar as HTMLElement);
  await user.click(filters.getByLabelText("Visual quality"));
  await user.click(filters.getByLabelText("Time sync"));
  await user.click(filters.getByLabelText("Sudden change"));
  await user.click(filters.getByLabelText("Extreme value"));
  await user.click(filters.getByLabelText("Metadata completeness"));
  await user.click(filters.getByLabelText("Multi-modal alignment"));
}

beforeEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  installMemoryStorage();
  globalThis.localStorage.clear();
  // 用例是按「导入页为默认 + 英文文案」写的,而 App 现在的默认页是「数据集质检」、
  // 默认语言是 zh(readStoredLanguage 为空时回退 "zh")。真实产品里这些也由主站 iframe
  // 用 URL 参数传进来,所以这里显式钉住,而不是去改 60 多个用例的定位文案。
  globalThis.history.replaceState({}, "", "/?page=import&lang=en");
});

test("starts with an empty dataset path and prompts for a local dataset", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValueOnce({
      ok: true,
      json: async () => formatsResponse(),
    }),
  );
  renderApp();

  const input = await screen.findByLabelText("Dataset path");

  expect(input).toHaveValue("");
  expect(input).toHaveAttribute("placeholder", "Enter a local dataset path");
  expect(screen.getByRole("button", { name: "Import dataset" })).toBeDisabled();
});

test("defaults to English and switches fixed UI copy to Chinese while preserving technical terms", async () => {
  const user = userEvent.setup();
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValueOnce({
      ok: true,
      json: async () => formatsResponse(),
    }),
  );
  renderApp();

  // 空态文案属于「数据集质检」页、导入表单按钮属于「导入 dataset」页，两者不再同屏。
  await user.click(await screen.findByRole("tab", { name: "Dataset QC" }));
  expect(screen.getByText("Open a robot dataset")).toBeInTheDocument();

  await user.click(screen.getByRole("button", { name: "中文" }));

  expect(screen.getByText("打开 robot dataset")).toBeInTheDocument();
  expect(screen.getByText("输入本地 dataset 路径后，即可检查并清洗 robot episodes。")).toBeInTheDocument();
  expect(globalThis.localStorage.getItem("robot-data-studio-language")).toBe("zh");

  await user.click(screen.getByRole("tab", { name: "导入 dataset" }));
  expect(screen.getByRole("button", { name: "导入 dataset" })).toBeInTheDocument();
});

test("hands an unmapped HDF5 folder from the batch scan over to the field map editor", async () => {
  const user = userEvent.setup();
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValueOnce({
        ok: true,
        json: async () => formatsResponse(),
      })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({
          root: "/data/robot",
          scanned_at: "2026-09-22 12:00:00",
          total_size_bytes: 1024,
          dataset_count: 0,
          unmapped_count: 1,
          truncated: false,
          datasets: [
            {
              path: "/data/robot/legacy",
              name: "legacy",
              kind: "unmapped_hdf5",
              format: null,
              format_label: null,
              size_bytes: 1024,
              total_episodes: null,
              total_frames: null,
              fps: null,
              duration_seconds: null,
              video_keys: [],
              scalar_keys: [],
              robot_type: null,
              has_fieldmap: false,
              error: "UnsupportedDatasetFormat: no adapter",
            },
          ],
        }),
      }),
  );
  renderApp();

  await user.click(await screen.findByRole("tab", { name: "Batch scan" }));
  fireEvent.change(screen.getByLabelText("Root path"), { target: { value: "/data/robot" } });
  await user.click(screen.getByRole("button", { name: "Scan" }));

  await user.click(await screen.findByRole("button", { name: "Configure field map" }));

  // 扫描页认不出的目录一键落到字段映射页并带上路径 —— 这就是私有格式的接入入口。
  expect(screen.getByText("HDF5 field map")).toBeInTheDocument();
  expect(screen.getByLabelText("Dataset path")).toHaveValue("/data/robot/legacy");
});

test("imports a dataset and renders its episodes", async () => {
  const user = userEvent.setup();
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValueOnce({
        ok: true,
        json: async () => formatsResponse(),
      })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({
          id: "project-1",
          dataset: {
            path: "/tmp/pusht",
            format: "lerobot",
            version: "v3.0",
            total_episodes: 206,
            total_frames: 25_650,
            fps: 10,
            robot_type: "unknown",
            video_keys: ["observation.image"],
            scalar_keys: ["observation.state", "action"],
            features: {},
          },
        }),
      })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => [
          {
            episode_index: 0,
            length: 161,
            duration_seconds: 16.1,
            tasks: ["Push the T-shaped block onto the T-shaped target."],
            subtasks: [
              {
                start_frame: 0,
                end_frame: 50,
                start_seconds: 0,
                end_seconds: 5,
                prompt: "Put the pen into the pen holder.",
                skill: "Insert",
                track: "default",
                is_mistake: false,
              },
            ],
            data_file: "data/chunk-000/file-000.parquet",
            video_files: {},
            video_start_seconds: {},
            video_end_seconds: {},
          },
        ],
      }),
  );
  renderApp();

  await importDatasetForTest(user);

  expect(await screen.findByText("206 episodes")).toBeInTheDocument();
  expect((await screen.findAllByText("Episode 000000")).length).toBeGreaterThan(0);
  expect(screen.getByText("Put the pen into the pen holder.")).toBeInTheDocument();
});

test("filters episodes by subtask prompt", async () => {
  const user = userEvent.setup();
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValueOnce({
        ok: true,
        json: async () => formatsResponse(),
      })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => projectResponse(),
      })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => episodesResponse(),
      }),
  );
  renderApp();

  await importDatasetForTest(user);
  await user.type(await screen.findByLabelText("Search / filter"), "close the laptop");

  expect(screen.getByRole("button", { name: /Episode 000001/ })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /Episode 000000/ })).not.toBeInTheDocument();
});

test("sends selected import format hint", async () => {
  const user = userEvent.setup();
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({
      ok: true,
      json: async () => formatsResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => projectResponse({ format: "act_hdf5", version: "act_hdf5" }),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => episodesResponse(),
    });
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await screen.findByRole("option", { name: "ACT HDF5" });
  await user.selectOptions(screen.getByLabelText("Import format"), "act_hdf5");
  await importDatasetForTest(user, "data/samples/aloha_static_coffee");

  expect(fetch).toHaveBeenNthCalledWith(
    2,
    "/api/projects",
    expect.objectContaining({
      method: "POST",
      body: JSON.stringify({ path: "data/samples/aloha_static_coffee", format_hint: "act_hdf5" }),
    }),
  );
});

test("selects configured sidebar filters and leaves setup-dependent filters unchecked on import", async () => {
  const user = userEvent.setup();
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValueOnce({ ok: true, json: async () => formatsResponse() })
      .mockResolvedValueOnce({ ok: true, json: async () => projectResponse() })
      .mockResolvedValueOnce({ ok: true, json: async () => episodesResponse() }),
  );
  renderApp();

  await importDatasetForTest(user);

  const sidebar = document.querySelector(".sidebar-tools");
  expect(sidebar).not.toBeNull();
  const filters = within(sidebar as HTMLElement);
  expect(await filters.findByLabelText("Visual quality")).toBeChecked();
  expect(filters.queryByLabelText("Blurred frames")).not.toBeInTheDocument();
  expect(filters.getAllByLabelText("Time sync")).toHaveLength(1);
  expect(filters.getByLabelText("Time sync")).toBeChecked();
  expect(filters.queryByLabelText("Action jump")).not.toBeInTheDocument();
  expect(filters.getByLabelText("Sudden change")).toBeChecked();
  expect(filters.getByLabelText("Extreme value")).toBeChecked();
  expect(filters.getByLabelText("Task / VLM validity")).not.toBeChecked();
  expect(filters.getByLabelText("Kinematic consistency")).not.toBeChecked();
  expect(filters.getByLabelText("Orientation alignment")).not.toBeChecked();
});

test("expands only one sidebar weight slider at a time", async () => {
  const user = userEvent.setup();
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValueOnce({ ok: true, json: async () => formatsResponse() })
      .mockResolvedValueOnce({ ok: true, json: async () => projectResponse() })
      .mockResolvedValueOnce({ ok: true, json: async () => episodesResponse() }),
  );
  renderApp();

  await importDatasetForTest(user);

  const sidebar = document.querySelector(".sidebar-tools");
  expect(sidebar).not.toBeNull();
  const filters = within(sidebar as HTMLElement);
  expect(filters.queryByLabelText("Sudden change weight")).not.toBeInTheDocument();

  await user.click(filters.getByRole("button", { name: "Expand Sudden change weight" }));
  expect(filters.getByLabelText("Sudden change weight")).toHaveValue("1.5");
  expect(filters.getByRole("button", { name: "Collapse Sudden change weight" })).toHaveAttribute(
    "aria-expanded",
    "true",
  );

  await user.click(filters.getByRole("button", { name: "Expand Time sync weight" }));
  expect(filters.queryByLabelText("Sudden change weight")).not.toBeInTheDocument();
  expect(filters.getByLabelText("Time sync weight")).toHaveValue("1.5");

  await user.click(filters.getByRole("button", { name: "Collapse Time sync weight" }));
  expect(filters.queryByLabelText("Time sync weight")).not.toBeInTheDocument();
});

test("exports selected episode to chosen format and shows report path", async () => {
  const user = userEvent.setup();
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({
      ok: true,
      json: async () => formatsResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => projectResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => episodesResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => exportResult(1),
    });
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await importDatasetForTest(user);
  await user.selectOptions(await screen.findByLabelText("Export format"), "umi_zarr");
  await user.clear(screen.getByLabelText("Output folder"));
  await user.type(screen.getByLabelText("Output folder"), "/tmp/user-exports");
  await user.click(await screen.findByRole("button", { name: "Export 1 episode" }));

  expect(fetch).toHaveBeenLastCalledWith(
    "/api/projects/project-1/exports",
    expect.objectContaining({
      method: "POST",
      body: JSON.stringify({
        episode_indexes: [0],
        format: "umi_zarr",
        options: { output_dir: "/tmp/user-exports" },
      }),
    }),
  );
  expect(await screen.findByText(/conversion_report.json/)).toBeInTheDocument();
});

test("normalizes quoted output folders before exporting", async () => {
  const user = userEvent.setup();
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({
      ok: true,
      json: async () => formatsResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => projectResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => episodesResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => exportResult(1),
    });
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await importDatasetForTest(user);
  await user.clear(await screen.findByLabelText("Output folder"));
  await user.type(screen.getByLabelText("Output folder"), "'/tmp/user exports'");
  await user.click(screen.getByRole("button", { name: "Export 1 episode" }));

  expect(fetch).toHaveBeenLastCalledWith(
    "/api/projects/project-1/exports",
    expect.objectContaining({
      method: "POST",
      body: JSON.stringify({
        episode_indexes: [0],
        format: "act_hdf5",
        options: { output_dir: "/tmp/user exports" },
      }),
    }),
  );
});

test("shows export errors in the viewer instead of failing silently", async () => {
  const user = userEvent.setup();
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({
      ok: true,
      json: async () => formatsResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => projectResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => episodesResponse(),
    })
    .mockResolvedValueOnce({
      ok: false,
      json: async () => ({ detail: "Export output directory must be a directory" }),
    });
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await importDatasetForTest(user);
  await user.type(await screen.findByLabelText("Output folder"), "data/samples/conversion_report.json");
  await user.click(screen.getByRole("button", { name: "Export 1 episode" }));

  expect(await screen.findByText("Export output directory must be a directory")).toBeInTheDocument();
});

test("builds a montage video for the selected episode and plays it inline", async () => {
  const user = userEvent.setup();
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({ ok: true, json: async () => formatsResponse() })
    .mockResolvedValueOnce({ ok: true, json: async () => projectResponse() })
    .mockResolvedValueOnce({ ok: true, json: async () => episodesResponse() })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => ({ montage_url: "/api/artifacts/project-1-episode-000000-montage-abcd.mp4" }),
    });
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await importDatasetForTest(user);
  await user.click(await screen.findByRole("button", { name: "Export montage video" }));

  expect(fetch).toHaveBeenLastCalledWith(
    "/api/projects/project-1/episodes/0/montage",
    expect.objectContaining({ method: "POST" }),
  );
  // 视频源必须过 apiUrl(): 根绝对的 /api/ 在子应用里会打到 NestJS 上。
  const video = await screen.findByLabelText("Montage video");
  expect(video.tagName).toBe("VIDEO");
  expect(video).toHaveAttribute(
    "src",
    "/api/artifacts/project-1-episode-000000-montage-abcd.mp4",
  );
  // 预览要贴着生成它的按钮, 不能被甩到页面最下面去。
  const panel = video.closest(".export-panel");
  const preview = video.closest(".montage-preview");
  expect(panel).not.toBeNull();
  expect(preview).not.toBeNull();
  const children = [...panel!.children];
  const actions = children.findIndex((child) => child.classList.contains("export-montage"));
  expect(actions).toBeGreaterThanOrEqual(0);
  expect(children.indexOf(preview!)).toBe(actions + 1);
});

test("resizes the quality report panel by dragging the workspace separator", async () => {
  const user = userEvent.setup();
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({
      ok: true,
      json: async () => formatsResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => projectResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => episodesResponse(),
    });
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await importDatasetForTest(user);
  const separator = await screen.findByRole("separator", { name: "Resize quality report panel" });
  const workspace = separator.closest(".workspace");
  expect(workspace).toHaveStyle({ "--quality-panel-width": "300px" });

  fireEvent(separator, new MouseEvent("pointerdown", { bubbles: true, clientX: 1010 }));
  fireEvent(document, new MouseEvent("pointermove", { bubbles: true, clientX: 940 }));
  fireEvent(document, new MouseEvent("pointerup", { bubbles: true }));

  expect(workspace).toHaveStyle({ "--quality-panel-width": "370px" });
});

test("exports all indexed episodes from the export panel scope", async () => {
  const user = userEvent.setup();
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({
      ok: true,
      json: async () => formatsResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => projectResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => episodesResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => exportResult(3),
    });
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await importDatasetForTest(user);
  await user.selectOptions(await screen.findByLabelText("Export scope"), "all");
  await user.click(await screen.findByRole("button", { name: "Export 3 episodes" }));

  expect(fetch).toHaveBeenLastCalledWith(
    "/api/projects/project-1/exports",
    expect.objectContaining({
      method: "POST",
      body: JSON.stringify({ episode_indexes: [0, 1, 2], format: "act_hdf5", options: {} }),
    }),
  );
});

test("exports manually checked episodes without changing the inspected episode", async () => {
  const user = userEvent.setup();
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({
      ok: true,
      json: async () => formatsResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => projectResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => episodesResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => exportResult(2),
    });
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await importDatasetForTest(user);
  expect(await screen.findByRole("heading", { name: "Episode 000000" })).toBeInTheDocument();
  await user.click(screen.getByLabelText("Add Episode 000000 to export"));
  await user.click(screen.getByLabelText("Add Episode 000002 to export"));
  await user.selectOptions(screen.getByLabelText("Export scope"), "checked");
  await user.click(screen.getByRole("button", { name: "Export 2 episodes" }));

  expect(screen.getByRole("heading", { name: "Episode 000000" })).toBeInTheDocument();
  expect(fetch).toHaveBeenLastCalledWith(
    "/api/projects/project-1/exports",
    expect.objectContaining({
      method: "POST",
      body: JSON.stringify({ episode_indexes: [0, 2], format: "act_hdf5", options: {} }),
    }),
  );
});

test("shows the active export scope count as the main export count", async () => {
  const user = userEvent.setup();
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({
      ok: true,
      json: async () => formatsResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => projectResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => episodesResponse(),
    });
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await importDatasetForTest(user);
  await user.click(screen.getByLabelText("Add Episode 000000 to export"));
  await user.click(screen.getByLabelText("Add Episode 000001 to export"));
  await user.click(screen.getByLabelText("Add Episode 000002 to export"));

  const exportCount = document.querySelector(".export-count");
  expect(exportCount).toHaveTextContent("Episodes11 in scope · 3 checked");
  expect(screen.getByRole("button", { name: "Export 1 episode" })).toBeInTheDocument();
});

test("exports the current filtered episode list", async () => {
  const user = userEvent.setup();
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({
      ok: true,
      json: async () => formatsResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => projectResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => episodesResponse(),
    })
    .mockResolvedValueOnce(pipelineJsonResponse())
    .mockResolvedValueOnce({
      ok: true,
      json: async () => exportResult(1),
    });
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await user.click(screen.getByRole("tab", { name: "VLM settings" }));
  await user.click(screen.getByLabelText("Enable VLM"));
  await importDatasetForTest(user);
  await user.click(await screen.findByRole("button", { name: "Run cleaning Pipeline" }));
  await clearDefaultSidebarFilters(user);
  expect(screen.getByLabelText("Task / VLM validity")).toBeChecked();
  await user.selectOptions(screen.getByLabelText("Export scope"), "filtered");
  await user.click(screen.getByRole("button", { name: "Export 1 episode" }));

  expect(fetch).toHaveBeenLastCalledWith(
    "/api/projects/project-1/exports",
    expect.objectContaining({
      method: "POST",
      body: JSON.stringify({ episode_indexes: [1], format: "act_hdf5", options: {} }),
    }),
  );
});

test("exports passed review and excluded cleaning status scopes", async () => {
  const user = userEvent.setup();
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({
      ok: true,
      json: async () => formatsResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => projectResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => episodesResponse(),
    })
    .mockResolvedValueOnce(pipelineJsonResponse())
    .mockResolvedValueOnce({
      ok: true,
      json: async () => exportResult(1),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => exportResult(1),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => exportResult(1),
    });
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await importDatasetForTest(user);
  await user.click(await screen.findByRole("button", { name: "Run cleaning Pipeline" }));

  await user.selectOptions(screen.getByLabelText("Export scope"), "status_passed");
  await user.click(screen.getByRole("button", { name: "Export 1 episode" }));
  expect(fetch).toHaveBeenLastCalledWith(
    "/api/projects/project-1/exports",
    expect.objectContaining({ body: JSON.stringify({ episode_indexes: [2], format: "act_hdf5", options: {} }) }),
  );

  await user.selectOptions(screen.getByLabelText("Export scope"), "status_review");
  await user.click(screen.getByRole("button", { name: "Export 1 episode" }));
  expect(fetch).toHaveBeenLastCalledWith(
    "/api/projects/project-1/exports",
    expect.objectContaining({ body: JSON.stringify({ episode_indexes: [0], format: "act_hdf5", options: {} }) }),
  );

  await user.selectOptions(screen.getByLabelText("Export scope"), "status_excluded");
  await user.click(screen.getByRole("button", { name: "Export 1 episode" }));
  expect(fetch).toHaveBeenLastCalledWith(
    "/api/projects/project-1/exports",
    expect.objectContaining({ body: JSON.stringify({ episode_indexes: [1], format: "act_hdf5", options: {} }) }),
  );
});

test("disables status export scopes before cleaning has run", async () => {
  const user = userEvent.setup();
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({
      ok: true,
      json: async () => formatsResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => projectResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => episodesResponse(),
    });
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await importDatasetForTest(user);

  expect(await screen.findByRole("option", { name: "Passed only" })).toBeDisabled();
  expect(screen.getByRole("option", { name: "Review only" })).toBeDisabled();
  expect(screen.getByRole("option", { name: "Excluded only" })).toBeDisabled();
  expect(fetch).toHaveBeenCalledTimes(3);
});

test("data filter checkboxes use filter summary when exporting current filtered episodes", async () => {
  const user = userEvent.setup();
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({
      ok: true,
      json: async () => formatsResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => projectResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => episodesResponse(),
    })
    .mockResolvedValueOnce(pipelineJsonResponse())
    .mockResolvedValueOnce({
      ok: true,
      json: async () => exportResult(1),
    });
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await importDatasetForTest(user);
  await user.click(await screen.findByRole("button", { name: "Run cleaning Pipeline" }));
  expect((await screen.findAllByText("Review")).length).toBeGreaterThan(0);
  await clearDefaultSidebarFilters(user);

  const episodePanel = document.querySelector(".episode-panel");
  expect(episodePanel).not.toBeNull();
  await user.click(within(episodePanel as HTMLElement).getByLabelText("Sudden change"));
  expect(within(episodePanel as HTMLElement).getByText("#000001")).toBeInTheDocument();
  expect(within(episodePanel as HTMLElement).queryByText("#000000")).not.toBeInTheDocument();

  await user.selectOptions(screen.getByLabelText("Export scope"), "filtered");
  await user.click(screen.getByRole("button", { name: "Export 1 episode" }));

  expect(fetch).toHaveBeenLastCalledWith(
    "/api/projects/project-1/exports",
    expect.objectContaining({
      method: "POST",
      body: JSON.stringify({ episode_indexes: [1], format: "act_hdf5", options: {} }),
    }),
  );
});

test("filtering episodes from the sidebar does not change enabled cleaning rules", async () => {
  const user = userEvent.setup();
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({
      ok: true,
      json: async () => formatsResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => projectResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => episodesResponse(),
    })
    .mockResolvedValueOnce(pipelineJsonResponse());
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await importDatasetForTest(user);
  const sidebar = document.querySelector(".sidebar-tools");
  expect(sidebar).not.toBeNull();
  const filters = within(sidebar as HTMLElement);

  await user.click(filters.getByLabelText("Sudden change"));
  expect(filters.getByLabelText("Sudden change")).not.toBeChecked();
  await user.click(await screen.findByRole("button", { name: "Run cleaning Pipeline" }));

  expect(fetch).toHaveBeenCalledWith(
    "/api/projects/project-1/pipeline/runs/stream",
    expect.objectContaining({
      method: "POST",
      body: expect.stringContaining('"enabled_filter_stages":["visual_quality","sudden_change","state_action_alignment","extreme_value","metadata_completeness","multimodal_alignment"]'),
    }),
  );
});

test("runs cleaning and renders episode status folders", async () => {
  const user = userEvent.setup();
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValueOnce({
        ok: true,
        json: async () => formatsResponse(),
      })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => projectResponse(),
      })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => episodesResponse(),
      })
      .mockResolvedValueOnce(pipelineJsonResponse()),
  );
  renderApp();

  await importDatasetForTest(user);
  await user.click(await screen.findByRole("button", { name: "Run cleaning Pipeline" }));

  expect((await screen.findAllByText("Review")).length).toBeGreaterThan(0);
  expect(screen.getAllByText("Exclude").length).toBeGreaterThan(0);
  expect(screen.getAllByText("Pass").length).toBeGreaterThan(0);
  expect(screen.getAllByText("#000000").length).toBeGreaterThan(0);
  expect(screen.getAllByText("72 / 100").length).toBeGreaterThan(0);
  expect(screen.getByText("Data quality")).toBeInTheDocument();
  expect(screen.getByText("Task success")).toBeInTheDocument();
  expect(screen.getByText("Not evaluated")).toBeInTheDocument();
});

test("opens a compact dataset cleaning report after a full pipeline run", async () => {
  const user = userEvent.setup();
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({ ok: true, json: async () => formatsResponse() })
    .mockResolvedValueOnce({
      ok: true,
      json: async () =>
        projectResponse({
          total_episodes: 3,
          total_frames: 421,
          robot_type: "aloha",
          features: {
            "observation.state": { dtype: "float32", shape: [14] },
            action: {
              dtype: "float32",
              shape: [14],
              names: {
                motors: [
                  "left_waist",
                  "left_shoulder",
                  "left_elbow",
                  "left_forearm_roll",
                  "left_wrist_angle",
                  "left_wrist_rotate",
                  "left_gripper",
                  "right_waist",
                  "right_shoulder",
                  "right_elbow",
                  "right_forearm_roll",
                  "right_wrist_angle",
                  "right_wrist_rotate",
                  "right_gripper",
                ],
              },
            },
          },
        }),
    })
    .mockResolvedValueOnce({ ok: true, json: async () => episodesResponse() })
    .mockResolvedValueOnce(pipelineJsonResponse())
    .mockResolvedValueOnce({
      ok: true,
      json: async () => reportSignalsResponse(0, "left_gripper"),
    })
    .mockResolvedValueOnce({ ok: true, json: async () => ({ status: "warmed" }) });
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await importDatasetForTest(user);
  await user.click(await screen.findByRole("button", { name: "Run cleaning Pipeline" }));

  expect(await screen.findByRole("heading", { name: "Cleaning Report" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Episode 000000" })).toBeInTheDocument();
  const embeddedReport = document.querySelector(".viewer-stage .cleaning-report-dashboard");
  expect(embeddedReport).not.toBeNull();
  expect(within(embeddedReport as HTMLElement).getByText("Episodes")).toBeInTheDocument();
  expect(within(embeddedReport as HTMLElement).getByText("Frames")).toBeInTheDocument();
  expect(within(embeddedReport as HTMLElement).getByText("Duration")).toBeInTheDocument();
  expect(within(embeddedReport as HTMLElement).getByText("Overall score")).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Data Contract" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Task & Sensors" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Quality findings" })).toBeInTheDocument();
  expect(screen.getByText("Joint action")).toBeInTheDocument();
  expect(screen.getAllByText("[14] · float32")).toHaveLength(2);
  expect(screen.getAllByText("Not declared").length).toBeGreaterThanOrEqual(2);
  expect(screen.queryByText("Lowest score episodes")).not.toBeInTheDocument();

  let statusStrip = document.querySelector(".report-status-strip");
  expect(statusStrip).not.toBeNull();
  expect(within(statusStrip as HTMLElement).getByRole("button", { name: /#000000/ })).toBeInTheDocument();
  expect(within(statusStrip as HTMLElement).getByRole("button", { name: /#000001/ })).toBeInTheDocument();
  expect(within(statusStrip as HTMLElement).getByRole("button", { name: /#000002/ })).toBeInTheDocument();
  expect(document.querySelector(".workspace")).not.toBeNull();
  expect(document.querySelector(".episode-panel")).not.toBeNull();
  expect(document.querySelector(".quality-panel")).toBeNull();
  expect(document.querySelector(".quality-resizer")).toBeNull();

  await user.click(screen.getByRole("button", { name: "Inspect episodes" }));
  expect(await screen.findByRole("heading", { name: "Episode 000000" })).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "Cleaning summary" })).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "View cleaning report" }));
  expect(await screen.findByRole("heading", { name: "Cleaning Report" })).toBeInTheDocument();

  statusStrip = document.querySelector(".report-status-strip");
  expect(statusStrip).not.toBeNull();
  await user.click(within(statusStrip as HTMLElement).getByRole("button", { name: /#000000/ }));
  expect(await screen.findByRole("heading", { name: "Episode 000000" })).toBeInTheDocument();
  expect(await screen.findByRole("heading", { name: "Rerun replay is ready to build" })).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "View cleaning report" }));
  expect(await screen.findByRole("heading", { name: "Cleaning Report" })).toBeInTheDocument();
});

test("replay in Rerun leaves the cleaning report and opens the viewer", async () => {
  globalThis.history.replaceState({}, "", "/?page=import&lang=en");
  const user = userEvent.setup();
  const fetchMock = installRouteFetch();
  renderApp();

  await runPipelineIntoReportMode(user);
  await user.click(screen.getByRole("button", { name: "Replay in Rerun" }));

  await waitFor(() => { expect(document.querySelector(".rerun-shell")).not.toBeNull(); });
  expect(document.querySelector(".cleaning-report-dashboard")).toBeNull();
  expect(fetchMock).toHaveBeenCalledWith(
    expect.stringContaining("/api/projects/project-1/episodes/0/recording"),
    expect.objectContaining({ method: "POST" }),
  );

  await user.click(screen.getByRole("button", { name: "View cleaning report" }));
  expect(await screen.findByRole("heading", { name: "Cleaning Report" })).toBeInTheDocument();
  expect(document.querySelector(".rerun-shell")).toBeNull();
});

test("the cleaning report entry point is hidden while the report is already open", async () => {
  globalThis.history.replaceState({}, "", "/?page=import&lang=en");
  const user = userEvent.setup();
  installRouteFetch();
  renderApp();

  // 整库跑完会自动进报告页
  await runPipelineIntoReportMode(user);
  expect(document.querySelector(".cleaning-report-dashboard")).not.toBeNull();
  // 报告已经打开了还留着入口按钮的话，点了只会重渲染同一页 —— 看起来就是"没反应"。
  expect(screen.queryByRole("button", { name: "View cleaning report" })).not.toBeInTheDocument();

  await user.click(screen.getByRole("button", { name: "Inspect episodes" }));
  await waitFor(() => { expect(document.querySelector(".cleaning-report-dashboard")).toBeNull(); });

  await user.click(screen.getByRole("button", { name: "View cleaning report" }));
  expect(await screen.findByRole("heading", { name: "Cleaning Report" })).toBeInTheDocument();
});

test("opening a sidebar filter leaves the cleaning report", async () => {
  globalThis.history.replaceState({}, "", "/?page=import&lang=en");
  const user = userEvent.setup();
  installRouteFetch();
  renderApp();

  await runPipelineIntoReportMode(user);

  const episodePanel = document.querySelector(".episode-panel");
  expect(episodePanel).not.toBeNull();
  await user.click(within(episodePanel as HTMLElement).getByRole("button", { name: "Visual quality" }));

  await waitFor(() => { expect(document.querySelector(".filter-detail-shell")).not.toBeNull(); });
  expect(document.querySelector(".cleaning-report-dashboard")).toBeNull();
});

test("loads report signals and switches the gripper episode", async () => {
  const user = userEvent.setup();
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({ ok: true, json: async () => formatsResponse() })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => projectResponse({ total_episodes: 3, total_frames: 421 }),
    })
    .mockResolvedValueOnce({ ok: true, json: async () => episodesResponse() })
    .mockResolvedValueOnce(pipelineJsonResponse())
    .mockResolvedValueOnce({
      ok: true,
      json: async () => reportSignalsResponse(0, "left_gripper"),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => reportSignalsResponse(1, "right_gripper"),
    });
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await importDatasetForTest(user);
  await user.click(await screen.findByRole("button", { name: "Run cleaning Pipeline" }));

  expect(await screen.findByRole("heading", { name: "Dataset Signals" })).toBeInTheDocument();
  expect(screen.getByText("left_gripper")).toBeInTheDocument();
  expect(screen.getByRole("img", { name: "Gripper opening curve" })).toBeInTheDocument();
  expect(screen.getByRole("img", { name: "Episode duration distribution" })).toBeInTheDocument();
  expect(screen.getAllByText("Mean 2.00s").length).toBeGreaterThan(0);
  expect(fetch).toHaveBeenCalledWith(
    "/api/projects/project-1/report-signals?episode_index=0",
    expect.objectContaining({ headers: { "Content-Type": "application/json" } }),
  );

  await user.selectOptions(screen.getByRole("combobox", { name: "Report episode" }), "1");

  expect(await screen.findByText("right_gripper")).toBeInTheDocument();
  expect(fetch).toHaveBeenCalledWith(
    "/api/projects/project-1/report-signals?episode_index=1",
    expect.objectContaining({ headers: { "Content-Type": "application/json" } }),
  );
});

test("keeps the duration chart when named gripper data is unavailable", async () => {
  const user = userEvent.setup();
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValueOnce({ ok: true, json: async () => formatsResponse() })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => projectResponse({ total_episodes: 3, total_frames: 421 }),
      })
      .mockResolvedValueOnce({ ok: true, json: async () => episodesResponse() })
      .mockResolvedValueOnce(pipelineJsonResponse())
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({
          ...reportSignalsResponse(0, "unused"),
          gripper_series: [],
          gripper_unavailable_reason: "no_named_gripper_dimensions",
        }),
      }),
  );
  renderApp();

  await importDatasetForTest(user);
  await user.click(await screen.findByRole("button", { name: "Run cleaning Pipeline" }));

  expect(
    await screen.findByText("No named gripper action dimensions were found."),
  ).toBeInTheDocument();
  expect(screen.getByRole("img", { name: "Episode duration distribution" })).toBeInTheDocument();
  expect(screen.queryByRole("img", { name: "Gripper opening curve" })).not.toBeInTheDocument();
});

test("includes the displayed signal values in the downloaded report", async () => {
  const user = userEvent.setup();
  let reportJson = "";
  const blobMock = vi.fn((parts: BlobPart[]) => {
    reportJson = String(parts[0] ?? "");
    return {} as Blob;
  });
  const clickMock = vi
    .spyOn(HTMLAnchorElement.prototype, "click")
    .mockImplementation(() => {});
  vi.stubGlobal("Blob", blobMock);
  vi.stubGlobal("URL", {
    createObjectURL: vi.fn(() => "blob:report"),
    revokeObjectURL: vi.fn(),
  });
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValueOnce({ ok: true, json: async () => formatsResponse() })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => projectResponse({ total_episodes: 3, total_frames: 421 }),
      })
      .mockResolvedValueOnce({ ok: true, json: async () => episodesResponse() })
      .mockResolvedValueOnce(pipelineJsonResponse())
      .mockResolvedValueOnce({
        ok: true,
        json: async () => reportSignalsResponse(0, "left_gripper"),
      }),
  );
  renderApp();

  await importDatasetForTest(user);
  await user.click(await screen.findByRole("button", { name: "Run cleaning Pipeline" }));
  await screen.findByText("left_gripper");
  await user.click(screen.getByRole("button", { name: "Export report" }));

  const payload = JSON.parse(reportJson);
  expect(payload.signals.episode_index).toBe(0);
  expect(payload.signals.gripper_series[0].label).toBe("left_gripper");
  expect(payload.signals.episode_durations).toHaveLength(3);
  expect(clickMock).toHaveBeenCalledOnce();
  clickMock.mockRestore();
});

test("marks saved results from an older scorer as requiring a rerun", async () => {
  const user = userEvent.setup();
  const summary = cleaningSummary();
  summary.requires_rerun = true;
  summary.previous_scorer_version = "score_lerobot_episodes-compatible-v1";
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValueOnce({ ok: true, json: async () => formatsResponse() })
      .mockResolvedValueOnce({ ok: true, json: async () => projectResponse() })
      .mockResolvedValueOnce({ ok: true, json: async () => episodesResponse() })
      .mockResolvedValueOnce(pipelineJsonResponse(summary)),
  );
  renderApp();

  await importDatasetForTest(user);
  await user.click(await screen.findByRole("button", { name: "Run cleaning Pipeline" }));

  expect(screen.getByText("Rerun required")).toBeInTheDocument();
  expect(
    screen.getByText("These saved scores use an older scoring version. Run the pipeline again."),
  ).toBeInTheDocument();
});

test("shows passed episodes in the status folder when default issue filters are selected", async () => {
  const user = userEvent.setup();
  const allPassedSummary = cleaningSummary();
  allPassedSummary.passed_count = 3;
  allPassedSummary.review_count = 0;
  allPassedSummary.excluded_count = 0;
  allPassedSummary.results = allPassedSummary.results.map((result) => ({
    ...result,
    score: 0.82,
    status: "passed",
    findings: [],
  }));
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValueOnce({
        ok: true,
        json: async () => formatsResponse(),
      })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => projectResponse(),
      })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => episodesResponse(),
      })
      .mockResolvedValueOnce(pipelineJsonResponse(allPassedSummary)),
  );
  renderApp();

  await importDatasetForTest(user);
  await user.click(await screen.findByRole("button", { name: "Run cleaning Pipeline" }));

  const episodePanel = document.querySelector(".episode-panel");
  expect(episodePanel).not.toBeNull();
  const panel = within(episodePanel as HTMLElement);
  expect(panel.getByRole("button", { name: "Collapse Pass folder" })).toBeInTheDocument();
  expect(panel.getByRole("button", { name: /#000000/ })).toBeInTheDocument();
  expect(panel.getByRole("button", { name: /#000001/ })).toBeInTheDocument();
  expect(panel.getByRole("button", { name: /#000002/ })).toBeInTheDocument();
});

test("collapses and expands cleaning status folders independently", async () => {
  const user = userEvent.setup();
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValueOnce({
        ok: true,
        json: async () => formatsResponse(),
      })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => projectResponse(),
      })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => episodesResponse(),
      })
      .mockResolvedValueOnce(pipelineJsonResponse()),
  );
  renderApp();

  await importDatasetForTest(user);
  await user.click(await screen.findByRole("button", { name: "Run cleaning Pipeline" }));
  await clearDefaultSidebarFilters(user);

  const episodePanel = document.querySelector(".episode-panel");
  expect(episodePanel).not.toBeNull();
  const panel = within(episodePanel as HTMLElement);
  expect(panel.getByRole("button", { name: /#000000/ })).toBeInTheDocument();
  expect(panel.getByRole("button", { name: /#000001/ })).toBeInTheDocument();
  expect(panel.getByRole("button", { name: /#000002/ })).toBeInTheDocument();

  await user.click(panel.getByRole("button", { name: "Collapse Review folder" }));
  expect(panel.queryByRole("button", { name: /#000000/ })).not.toBeInTheDocument();
  expect(panel.getByRole("button", { name: /#000001/ })).toBeInTheDocument();
  expect(panel.getByRole("button", { name: /#000002/ })).toBeInTheDocument();
  expect(panel.getByRole("button", { name: "Expand Review folder" })).toHaveAttribute("aria-expanded", "false");

  await user.click(panel.getByRole("button", { name: "Collapse Exclude folder" }));
  expect(panel.queryByRole("button", { name: /#000001/ })).not.toBeInTheDocument();
  expect(panel.getByRole("button", { name: /#000002/ })).toBeInTheDocument();

  await user.click(panel.getByRole("button", { name: "Expand Review folder" }));
  expect(panel.getByRole("button", { name: /#000000/ })).toBeInTheDocument();
  expect(panel.queryByRole("button", { name: /#000001/ })).not.toBeInTheDocument();
});

test("checks visible episodes in a cleaning status folder for export", async () => {
  const user = userEvent.setup();
  const summary = cleaningSummary();
  summary.results[1] = {
    ...summary.results[1],
    score: 0.68,
    status: "review",
    findings: [{ code: "time_sync", severity: "warn", message: "RGB / state offset is around 67ms." }],
  };
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({
      ok: true,
      json: async () => formatsResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => projectResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => episodesResponse(),
    })
    .mockResolvedValueOnce(pipelineJsonResponse(summary))
    .mockResolvedValueOnce({
      ok: true,
      json: async () => reportSignalsResponse(0, "left_gripper"),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => exportResult(1),
    });
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await importDatasetForTest(user);
  await user.click(await screen.findByRole("button", { name: "Run cleaning Pipeline" }));
  await clearDefaultSidebarFilters(user);
  await user.type(screen.getByLabelText("Search / filter"), "close the laptop");
  await user.click(screen.getByLabelText("Select all visible Review episodes for export"));
  await user.selectOptions(screen.getByLabelText("Export scope"), "checked");
  await user.click(screen.getByRole("button", { name: "Export 1 episode" }));

  expect(fetch).toHaveBeenLastCalledWith(
    "/api/projects/project-1/exports",
    expect.objectContaining({
      method: "POST",
      body: JSON.stringify({ episode_indexes: [1], format: "act_hdf5", options: {} }),
    }),
  );
});

test("records a verification that does not yet change the episode status", async () => {
  const user = userEvent.setup();
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({
      ok: true,
      json: async () => formatsResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => projectResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => episodesResponse(),
    })
    .mockResolvedValueOnce(pipelineJsonResponse())
    .mockResolvedValueOnce({
      ok: true,
      json: async () => ({
        ...cleaningSummary().results[0],
        review: reviewTrail({
          verification: {
            action: "verify",
            actor: { uuid: null, name: null, email: null, role: null, anonymous: true },
            at: "2026-09-22T12:00:00Z",
            note: null,
          },
          stage: "verified",
        }),
      }),
    });
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await importDatasetForTest(user);
  await user.click(await screen.findByRole("button", { name: "Run cleaning Pipeline" }));
  await user.click(await screen.findByRole("button", { name: "Verify" }));

  expect(fetch).toHaveBeenLastCalledWith(
    "/api/projects/project-1/episodes/0/decision",
    expect.objectContaining({
      method: "PATCH",
      body: JSON.stringify({ action: "verify" }),
    }),
  );
});

test("approving is only offered after the episode has been verified", async () => {
  const user = userEvent.setup();
  const approved = {
    ...cleaningSummary().results[0],
    status: "passed",
    source: "manual",
    review: reviewTrail({
      verification: {
        action: "verify",
        actor: { uuid: null, name: null, email: null, role: null, anonymous: true },
        at: "2026-09-22T12:00:00Z",
        note: null,
      },
      approval: {
        action: "approve",
        actor: { uuid: null, name: null, email: null, role: null, anonymous: true },
        at: "2026-09-22T12:05:00Z",
        note: null,
      },
      stage: "approved",
    }),
  };
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({ ok: true, json: async () => formatsResponse() })
    .mockResolvedValueOnce({ ok: true, json: async () => projectResponse() })
    .mockResolvedValueOnce({ ok: true, json: async () => episodesResponse() })
    .mockResolvedValueOnce(pipelineJsonResponse())
    .mockResolvedValueOnce({
      ok: true,
      json: async () => ({
        ...cleaningSummary().results[0],
        review: reviewTrail({
          verification: {
            action: "verify",
            actor: { uuid: null, name: null, email: null, role: null, anonymous: true },
            at: "2026-09-22T12:00:00Z",
            note: null,
          },
          stage: "verified",
        }),
      }),
    })
    .mockResolvedValueOnce({ ok: true, json: async () => approved });
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await importDatasetForTest(user);
  await user.click(await screen.findByRole("button", { name: "Run cleaning Pipeline" }));

  // 先核验: 这一步只留痕, 不该出现「批准」。
  expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
  await user.click(await screen.findByRole("button", { name: "Verify" }));

  // 核验后停在原集, 直接给出「批准」—— 跳走的话用户还得自己找回来。
  await user.click(await screen.findByRole("button", { name: "Approve" }));

  expect(fetch).toHaveBeenLastCalledWith(
    "/api/projects/project-1/episodes/0/decision",
    expect.objectContaining({
      method: "PATCH",
      body: JSON.stringify({ action: "approve" }),
    }),
  );
});

test("advances to the next review episode after a manual decision", async () => {
  const user = userEvent.setup();
  const summary = cleaningSummary();
  summary.review_count = 2;
  summary.excluded_count = 0;
  summary.results[1] = { ...summary.results[1], score: 0.68, status: "review" };
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({
      ok: true,
      json: async () => formatsResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => projectResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => episodesResponse(),
    })
    .mockResolvedValueOnce(pipelineJsonResponse(summary))
    .mockResolvedValueOnce({
      ok: true,
      json: async () => ({ recording_url: "/api/artifacts/episode-000000.rrd" }),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => ({
        ...summary.results[0],
        review: reviewTrail({
          verification: {
            action: "verify",
            actor: { uuid: null, name: null, email: null, role: null, anonymous: true },
            at: "2026-09-22T12:00:00Z",
            note: null,
          },
          stage: "verified",
        }),
      }),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => ({
        ...summary.results[0],
        status: "passed",
        source: "manual",
      }),
    })
    .mockResolvedValueOnce({ ok: true, json: async () => ({ status: "warmed" }) })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => ({ recording_url: "/api/artifacts/episode-000001.rrd" }),
    });
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await importDatasetForTest(user);
  await user.click(await screen.findByRole("button", { name: "Run cleaning Pipeline" }));
  await user.click(await screen.findByRole("button", { name: "Replay in Rerun" }));
  await user.click(await screen.findByRole("button", { name: "Verify" }));
  await user.click(await screen.findByRole("button", { name: "Approve" }));

  expect(await screen.findByRole("heading", { name: "Episode 000001" })).toBeInTheDocument();
  expect(fetch).toHaveBeenCalledWith(
    "/api/projects/project-1/episodes/1/recording",
    expect.objectContaining({ method: "POST" }),
  );
});

test("advances to the next passed episode after rejecting one from the pass folder", async () => {
  const user = userEvent.setup();
  const summary = cleaningSummary();
  summary.passed_count = 2;
  summary.review_count = 0;
  summary.excluded_count = 1;
  summary.results = [
    { ...summary.results[0], episode_index: 0, score: 0.7, status: "passed", findings: [] },
    { ...summary.results[1], episode_index: 1, score: 0.9, status: "passed", findings: [] },
    { ...summary.results[2], episode_index: 2, score: 0.95, status: "excluded", findings: [] },
  ];
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({ ok: true, json: async () => formatsResponse() })
    .mockResolvedValueOnce({ ok: true, json: async () => projectResponse({ total_episodes: 3 }) })
    .mockResolvedValueOnce({ ok: true, json: async () => episodesResponse() })
    .mockResolvedValueOnce(pipelineJsonResponse(summary))
    .mockResolvedValueOnce({
      ok: true,
      json: async () => reportSignalsResponse(0, "left_gripper"),
    })
    .mockResolvedValueOnce({ ok: true, json: async () => ({ recording_url: "/api/artifacts/episode-000000.rrd" }) })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => ({ ...summary.results[0], status: "excluded", source: "manual" }),
    })
    .mockResolvedValueOnce({ ok: true, json: async () => ({ status: "warmed" }) })
    .mockResolvedValueOnce({ ok: true, json: async () => ({ recording_url: "/api/artifacts/episode-000001.rrd" }) });
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await importDatasetForTest(user);
  await user.click(await screen.findByRole("button", { name: "Run cleaning Pipeline" }));
  await user.click(await screen.findByRole("button", { name: "Inspect episodes" }));
  await user.click(await screen.findByRole("button", { name: "Replay in Rerun" }));
  await user.click(await screen.findByRole("button", { name: "Reject" }));

  expect(await screen.findByRole("heading", { name: "Episode 000001" })).toBeInTheDocument();
  expect(fetch).toHaveBeenCalledWith(
    "/api/projects/project-1/episodes/1/recording",
    expect.objectContaining({ method: "POST" }),
  );
});

test("stays on the current episode when its status folder is emptied by the decision", async () => {
  const user = userEvent.setup();
  const summary = cleaningSummary();
  summary.passed_count = 1;
  summary.review_count = 0;
  summary.excluded_count = 2;
  summary.results = [
    { ...summary.results[0], episode_index: 0, score: 0.3, status: "passed", findings: [] },
    { ...summary.results[1], episode_index: 1, score: 0.5, status: "excluded", findings: [] },
    { ...summary.results[2], episode_index: 2, score: 0.6, status: "excluded", findings: [] },
  ];
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({ ok: true, json: async () => formatsResponse() })
    .mockResolvedValueOnce({ ok: true, json: async () => projectResponse({ total_episodes: 3 }) })
    .mockResolvedValueOnce({ ok: true, json: async () => episodesResponse() })
    .mockResolvedValueOnce(pipelineJsonResponse(summary))
    .mockResolvedValueOnce({
      ok: true,
      json: async () => reportSignalsResponse(0, "left_gripper"),
    })
    .mockResolvedValueOnce({ ok: true, json: async () => ({ recording_url: "/api/artifacts/episode-000000.rrd" }) })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => ({ ...summary.results[0], status: "excluded", source: "manual" }),
    });
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await importDatasetForTest(user);
  await user.click(await screen.findByRole("button", { name: "Run cleaning Pipeline" }));
  await user.click(await screen.findByRole("button", { name: "Inspect episodes" }));
  await user.click(await screen.findByRole("button", { name: "Replay in Rerun" }));
  await user.click(await screen.findByRole("button", { name: "Reject" }));

  await waitFor(() =>
    { expect(fetch).toHaveBeenLastCalledWith(
      "/api/projects/project-1/episodes/0/decision",
      expect.objectContaining({ method: "PATCH" }),
    ); },
  );
  expect(screen.getByRole("heading", { name: "Episode 000000" })).toBeInTheDocument();
  expect(fetch).not.toHaveBeenCalledWith(
    "/api/projects/project-1/episodes/1/recording",
    expect.objectContaining({ method: "POST" }),
  );
  expect(fetch).not.toHaveBeenCalledWith(
    "/api/projects/project-1/episodes/2/recording",
    expect.objectContaining({ method: "POST" }),
  );
});

test("filters cleaning results by search and finding type", async () => {
  const user = userEvent.setup();
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValueOnce({
        ok: true,
        json: async () => formatsResponse(),
      })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => projectResponse(),
      })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => episodesResponse(),
      })
      .mockResolvedValueOnce(pipelineJsonResponse()),
  );
  renderApp();

  await user.click(screen.getByRole("tab", { name: "VLM settings" }));
  await user.click(screen.getByLabelText("Enable VLM"));
  await importDatasetForTest(user);
  await user.click(await screen.findByRole("button", { name: "Run cleaning Pipeline" }));
  await clearDefaultSidebarFilters(user);
  await user.type(await screen.findByLabelText("Search / filter"), "000001");

  const episodePanel = document.querySelector(".episode-panel");
  expect(episodePanel).not.toBeNull();
  expect(within(episodePanel as HTMLElement).queryByText("#000000")).not.toBeInTheDocument();
  expect(within(episodePanel as HTMLElement).getByText("#000001")).toBeInTheDocument();

  await user.clear(screen.getByLabelText("Search / filter"));
  expect(screen.getByLabelText("Task / VLM validity")).toBeChecked();

  expect(within(episodePanel as HTMLElement).queryByText("#000000")).not.toBeInTheDocument();
  expect(within(episodePanel as HTMLElement).getByText("#000001")).toBeInTheDocument();
});

test("renders the data filters without Qwen branding", async () => {
  const user = userEvent.setup();
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValueOnce({
        ok: true,
        json: async () => formatsResponse(),
      })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => projectResponse(),
      })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => episodesResponse(),
      }),
  );
  renderApp();

  await importDatasetForTest(user);

  expect((await screen.findAllByText("Visual quality")).length).toBeGreaterThan(0);
  expect((await screen.findAllByText("Sudden change")).length).toBeGreaterThan(0);
  expect(screen.getAllByText("Time sync").length).toBeGreaterThan(0);
  expect(screen.getAllByText("Extreme value").length).toBeGreaterThan(0);
  expect(screen.getAllByText("Kinematic consistency").length).toBeGreaterThan(0);
  expect(screen.getAllByText("Orientation alignment").length).toBeGreaterThan(0);
  expect(screen.queryByText(/qwen/i)).not.toBeInTheDocument();
});

test("opens the visual quality detail view from the filter label", async () => {
  const user = userEvent.setup();
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({
      ok: true,
      json: async () => formatsResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => projectResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => episodesResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => filterDetailResponse("visual_quality"),
    });
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await importDatasetForTest(user);
  await user.click(await screen.findByRole("button", { name: "Visual quality" }));

  expect(await screen.findByRole("heading", { name: "Visual quality" })).toBeInTheDocument();
  expect(screen.getByText("1 issue interval")).toBeInTheDocument();
  expect(screen.getByText("1 / 1 affected")).toBeInTheDocument();
  expect(screen.getByText("Pass with 1 low-rate anomaly")).toBeInTheDocument();
  expect(screen.getAllByText("Frame 2").length).toBeGreaterThan(0);
  expect(screen.getByRole("button", { name: "Metrics & thresholds" })).toHaveAttribute(
    "aria-expanded",
    "false",
  );
  expect(
    screen.getByRole("img", { name: "Blur evidence at frame 2 from cam_high" }),
  ).toHaveAttribute(
    "src",
    expect.stringContaining(
      "/api/projects/project-1/episodes/0/visual-quality/frame?camera=cam_high&frame=2&width=640",
    ),
  );
  await user.click(screen.getByRole("button", { name: /Blur evidence at frame 2/ }));
  expect(screen.getByRole("dialog", { name: "Blur evidence at frame 2 from cam_high" }))
    .toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Close preview" }));
  await user.click(screen.getByRole("button", { name: "Metrics & thresholds" }));
  expect(screen.getByRole("img", { name: "sharpness over time" })).toBeInTheDocument();
  fireEvent.error(screen.getByRole("img", { name: "Blur evidence at frame 2 from cam_high" }));
  expect(screen.getByText("Image unavailable")).toBeInTheDocument();
  expect(fetch).toHaveBeenLastCalledWith(
    "/api/projects/project-1/filters/visual_quality/episodes/0",
    expect.any(Object),
  );
});

test("opens the matching filter detail view from a quality issue card", async () => {
  const user = userEvent.setup();
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({
      ok: true,
      json: async () => formatsResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => projectResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => episodesResponse(),
    })
    .mockResolvedValueOnce(pipelineJsonResponse({
      ...cleaningSummary(),
      results: [
        {
          ...cleaningSummary().results[0],
          findings: [
            {
              code: "visual_quality",
              severity: "warn",
              message: "Visual quality issues require review. Count: 4.",
            },
          ],
        },
        ...cleaningSummary().results.slice(1),
      ],
    }))
    .mockResolvedValueOnce({
      ok: true,
      json: async () => filterDetailResponse("visual_quality"),
    });
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await importDatasetForTest(user);
  await user.click(await screen.findByRole("button", { name: "Run cleaning Pipeline" }));
  await user.click(await screen.findByRole("button", { name: "Visual quality issues require review. Count: 4." }));

  expect(await screen.findByRole("heading", { name: "Visual quality" })).toBeInTheDocument();
  expect(fetch).toHaveBeenLastCalledWith(
    "/api/projects/project-1/filters/visual_quality/episodes/0",
    expect.any(Object),
  );
});

test("switches between issue details for the selected episode", async () => {
  const user = userEvent.setup();
  const summary = cleaningSummary();
  summary.results[0] = {
    ...summary.results[0],
    findings: [
      {
        code: "visual_quality",
        severity: "warn",
        message: "Visual quality issues require review. Count: 2.",
      },
      {
        code: "video_missing",
        severity: "warn",
        message: "A camera stream is missing.",
      },
      {
        code: "action_jump",
        severity: "warn",
        message: "Sudden motion or action changes require review. Count: 1.",
      },
      {
        code: "time_sync",
        severity: "warn",
        message: "Timestamp synchronization requires review. Count: 1.",
      },
      {
        code: "vlm_failed",
        severity: "warn",
        message: "VLM semantic check failed.",
      },
    ],
  };
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({
      ok: true,
      json: async () => formatsResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => projectResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => episodesResponse(),
    })
    .mockResolvedValueOnce(pipelineJsonResponse(summary))
    .mockResolvedValueOnce({
      ok: true,
      json: async () => filterDetailResponse("visual_quality"),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => filterDetailResponse("state_action_alignment"),
    });
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await importDatasetForTest(user);
  await user.click(await screen.findByRole("button", { name: "Run cleaning Pipeline" }));
  await user.click(await screen.findByRole("button", {
    name: "Visual quality issues require review. Count: 2.",
  }));

  expect(await screen.findByRole("tab", { name: "Visual quality", selected: true })).toBeInTheDocument();
  expect(screen.getByRole("tab", { name: "Sudden change", selected: false })).toBeInTheDocument();
  expect(screen.getByRole("tab", { name: "Time sync", selected: false })).toBeInTheDocument();
  // 顶栏导航也是 role="tab"，这里只数「本集问题」那一组。
  const issueTabs = document.querySelector(".episode-issue-tabs")!;
  expect(within(issueTabs).getAllByRole("tab")).toHaveLength(3);

  await user.click(screen.getByRole("tab", { name: "Time sync" }));

  expect(await screen.findByRole("heading", { name: "Time sync" })).toBeInTheDocument();
  expect(screen.getByRole("tab", { name: "Time sync", selected: true })).toBeInTheDocument();
  expect(fetch).toHaveBeenLastCalledWith(
    "/api/projects/project-1/filters/state_action_alignment/episodes/0",
    expect.any(Object),
  );
});

test("hides manual decision buttons in filter detail before cleaning has run", async () => {
  const user = userEvent.setup();
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({
      ok: true,
      json: async () => formatsResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => projectResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => episodesResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => filterDetailResponse("visual_quality"),
    });
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await importDatasetForTest(user);
  await user.click(await screen.findByRole("button", { name: "Visual quality" }));

  expect(await screen.findByRole("heading", { name: "Visual quality" })).toBeInTheDocument();
  const qualityPanel = document.querySelector(".quality-panel");
  expect(qualityPanel).not.toBeNull();
  expect(within(qualityPanel as HTMLElement).queryByRole("button", { name: "Verify" })).not.toBeInTheDocument();
  expect(within(qualityPanel as HTMLElement).queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
  expect(within(qualityPanel as HTMLElement).queryByRole("button", { name: "Reject" })).not.toBeInTheDocument();
  expect(within(qualityPanel as HTMLElement).getByRole("button", { name: "Rerun this episode" })).toBeInTheDocument();
});

test("records a verification from the filter detail quality panel", async () => {
  const user = userEvent.setup();
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({
      ok: true,
      json: async () => formatsResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => projectResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => episodesResponse(),
    })
    .mockResolvedValueOnce(pipelineJsonResponse())
    .mockResolvedValueOnce({
      ok: true,
      json: async () => filterDetailResponse("visual_quality"),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => ({
        ...cleaningSummary().results[0],
        status: "passed",
        source: "manual",
      }),
    });
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await importDatasetForTest(user);
  await user.click(await screen.findByRole("button", { name: "Run cleaning Pipeline" }));
  await user.click(await screen.findByRole("button", { name: "Visual quality" }));

  const qualityPanel = document.querySelector(".quality-panel");
  expect(qualityPanel).not.toBeNull();
  await user.click(within(qualityPanel as HTMLElement).getByRole("button", { name: "Verify" }));

  expect(fetch).toHaveBeenLastCalledWith(
    "/api/projects/project-1/episodes/0/decision",
    expect.objectContaining({
      method: "PATCH",
      body: JSON.stringify({ action: "verify" }),
    }),
  );
});

test("opens the extreme value detail view from the filter label", async () => {
  const user = userEvent.setup();
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({
      ok: true,
      json: async () => formatsResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => projectResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => episodesResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => filterDetailResponse("extreme_value"),
    });
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await importDatasetForTest(user);
  await user.click(await screen.findByRole("button", { name: "Extreme value" }));

  expect(await screen.findByRole("heading", { name: "Extreme value" })).toBeInTheDocument();
  expect(screen.getAllByText("q01").length).toBeGreaterThan(0);
  expect(screen.getAllByText("q99").length).toBeGreaterThan(0);
  expect(screen.getByText("frame 12")).toBeInTheDocument();
  expect(fetch).toHaveBeenLastCalledWith(
    "/api/projects/project-1/filters/extreme_value/episodes/0",
    expect.any(Object),
  );
});

test("opens the time sync detail view from the filter label", async () => {
  const user = userEvent.setup();
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({
      ok: true,
      json: async () => formatsResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => projectResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => episodesResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => filterDetailResponse("state_action_alignment"),
    });
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await importDatasetForTest(user);
  await user.click(await screen.findByRole("button", { name: "Time sync" }));

  expect(await screen.findByRole("heading", { name: "Time sync" })).toBeInTheDocument();
  expect(screen.getByText("timestamp_gap")).toBeInTheDocument();
  expect(fetch).toHaveBeenLastCalledWith(
    "/api/projects/project-1/filters/state_action_alignment/episodes/0",
    expect.any(Object),
  );
});

test("opens the kinematic consistency view with URDF configuration controls", async () => {
  const user = userEvent.setup();
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValueOnce({
        ok: true,
        json: async () => formatsResponse(),
      })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => projectResponse(),
      })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => episodesResponse(),
      })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => filterDetailResponse("kinematic_consistency"),
      }),
  );
  renderApp();

  await importDatasetForTest(user);
  await user.click(await screen.findByRole("button", { name: "Kinematic consistency" }));

  expect(await screen.findByRole("heading", { name: "Kinematic consistency" })).toBeInTheDocument();
  expect(screen.getByLabelText("Import URDF")).toBeInTheDocument();
  expect(screen.getByLabelText("End-effector link")).toBeInTheDocument();
  expect(screen.getByLabelText("Joint names")).toBeInTheDocument();
  expect(screen.getByLabelText("EEF position indices")).toBeInTheDocument();
  expect(screen.getByText(/Pinocchio/)).toBeInTheDocument();
});

test("restores configured kinematics from imported project filter config", async () => {
  const user = userEvent.setup();
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValueOnce({
        ok: true,
        json: async () => formatsResponse(),
      })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => projectResponse({ filter_config: configuredFilterConfigResponse() }),
      })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => episodesResponse(),
      }),
  );
  renderApp();

  await importDatasetForTest(user);

  const sidebar = document.querySelector(".sidebar-tools");
  expect(sidebar).not.toBeNull();
  const filters = within(sidebar as HTMLElement);
  expect(filters.getByLabelText("Kinematic consistency")).toBeChecked();
  expect(filters.getByLabelText("Kinematic consistency")).toBeEnabled();
  await user.click(filters.getByRole("button", { name: "Expand Kinematic consistency weight" }));
  expect(filters.getByLabelText("Kinematic consistency weight")).toBeEnabled();
});

test("sends VLM settings when running cleaning", async () => {
  const user = userEvent.setup();
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({
      ok: true,
      json: async () => formatsResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => projectResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => episodesResponse(),
    })
    .mockResolvedValueOnce(pipelineJsonResponse());
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await user.click(screen.getByRole("tab", { name: "VLM settings" }));
  await user.click(screen.getByLabelText("Enable VLM"));
  await user.clear(screen.getByLabelText("VLM API Base URL"));
  await user.type(screen.getByLabelText("VLM API Base URL"), "http://localhost:11434/v1");
  await user.clear(screen.getByLabelText("VLM model"));
  await user.type(screen.getByLabelText("VLM model"), "gpt-4o-mini");
  const promptInput = screen.getByLabelText("VLM Prompt");
  await user.clear(promptInput);
  await user.click(promptInput);
  await user.paste("Return JSON. Task: {task}");
  await importDatasetForTest(user);
  await user.click(await screen.findByRole("button", { name: "Run cleaning Pipeline" }));

  expect(fetch).toHaveBeenCalledWith(
    "/api/projects/project-1/pipeline/runs/stream",
    expect.objectContaining({
      method: "POST",
      body: JSON.stringify({
        pass_threshold: 0.8,
        review_threshold: 0.6,
        enabled_filter_stages: [
          "visual_quality",
          "sudden_change",
          "state_action_alignment",
          "extreme_value",
          "metadata_completeness",
          "multimodal_alignment",
        ],
        quality_weights: {
          visual_quality: 1.5,
          sudden_change: 1.5,
          state_action_alignment: 1.5,
          extreme_value: 2,
          metadata_completeness: 1,
          multimodal_alignment: 1.5,
          task_success: 2,
        },
        vlm: {
          enabled: true,
          provider: "OpenAI",
          model: "gpt-4o-mini",
          api_base_url: "http://localhost:11434/v1",
          prompt: "Return JSON. Task: {task}",
          sample_frames: 4,
        },
      }),
    }),
  );
});

test("does not overwrite saved VLM settings when running cleaning without local edits", async () => {
  const user = userEvent.setup();
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({
      ok: true,
      json: async () => formatsResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => projectResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => episodesResponse(),
    })
    .mockResolvedValueOnce(pipelineJsonResponse());
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await importDatasetForTest(user);
  await user.click(await screen.findByRole("button", { name: "Run cleaning Pipeline" }));

  const pipelineCall = fetch.mock.calls.find(([url]) => url === "/api/projects/project-1/pipeline/runs/stream");
  expect(pipelineCall).toBeDefined();
  const body = JSON.parse(pipelineCall?.[1]?.body as string);
  expect(body).not.toHaveProperty("vlm");
  expect(fetch).not.toHaveBeenCalledWith("/api/projects/project-1/vlm-settings", expect.any(Object));
});

test("shows all eight principles and keeps configurable checks off until configured", async () => {
  const user = userEvent.setup();
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({
      ok: true,
      json: async () => formatsResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => projectResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => episodesResponse(),
    })
    .mockResolvedValueOnce(pipelineJsonResponse());
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await importDatasetForTest(user);
  const sidebar = document.querySelector(".sidebar-tools");
  expect(sidebar).not.toBeNull();
  const filters = within(sidebar as HTMLElement);

  expect(filters.getByLabelText("Visual quality")).toBeChecked();
  expect(filters.getByLabelText("Sudden change")).toBeChecked();
  expect(filters.getByLabelText("Time sync")).toBeChecked();
  expect(filters.getByLabelText("Extreme value")).toBeChecked();
  expect(filters.getByLabelText("Metadata completeness")).toBeChecked();
  expect(filters.getByLabelText("Kinematic consistency")).not.toBeChecked();
  expect(filters.getByLabelText("Task / VLM validity")).not.toBeChecked();
  expect(filters.getByLabelText("Orientation alignment")).not.toBeChecked();

  await user.click(filters.getByRole("button", { name: "Expand Task / VLM validity weight" }));
  expect(filters.getByLabelText("Task / VLM validity weight")).toBeDisabled();
  await user.click(await screen.findByRole("button", { name: "Run cleaning Pipeline" }));

  expect(fetch).toHaveBeenCalledWith(
    "/api/projects/project-1/pipeline/runs/stream",
    expect.objectContaining({
      method: "POST",
      body: expect.stringContaining('"enabled_filter_stages":["visual_quality","sudden_change","state_action_alignment","extreme_value","metadata_completeness","multimodal_alignment"]'),
    }),
  );
  const body = JSON.parse(fetch.mock.calls.at(-1)?.[1]?.body as string);
  expect(body.quality_weights).not.toHaveProperty("kinematic_consistency");
  expect(body.quality_weights).not.toHaveProperty("orientation_alignment");
  expect(body.quality_weights).not.toHaveProperty("task_success");
});

test("sends selected cleaning rules and slider weights when running cleaning", async () => {
  const user = userEvent.setup();
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({
      ok: true,
      json: async () => formatsResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => projectResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => episodesResponse(),
    })
    .mockResolvedValueOnce(pipelineJsonResponse());
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await importDatasetForTest(user);
  const sidebar = document.querySelector(".sidebar-tools");
  expect(sidebar).not.toBeNull();
  const filters = within(sidebar as HTMLElement);
  expect(filters.queryByLabelText("Sudden change weight")).not.toBeInTheDocument();
  await user.click(filters.getByRole("button", { name: "Expand Sudden change weight" }));
  expect(filters.getByLabelText("Sudden change weight")).toHaveValue("1.5");
  expect(screen.queryByText("Cleaning rules")).not.toBeInTheDocument();
  await user.click(filters.getByRole("button", { name: "Expand Time sync weight" }));
  fireEvent.change(filters.getByLabelText("Time sync weight"), { target: { value: "2.5" } });
  await user.click(await screen.findByRole("button", { name: "Run cleaning Pipeline" }));

  expect(fetch).toHaveBeenCalledWith(
    "/api/projects/project-1/pipeline/runs/stream",
    expect.objectContaining({
      method: "POST",
      body: JSON.stringify({
        pass_threshold: 0.8,
        review_threshold: 0.6,
        enabled_filter_stages: [
          "visual_quality",
          "sudden_change",
          "state_action_alignment",
          "extreme_value",
          "metadata_completeness",
          "multimodal_alignment",
        ],
        quality_weights: {
          visual_quality: 1.5,
          sudden_change: 1.5,
          state_action_alignment: 2.5,
          extreme_value: 2,
          metadata_completeness: 1,
          multimodal_alignment: 1.5,
        },
      }),
    }),
  );
});

test("runs cleaning only for the selected episode from the right quality panel", async () => {
  const user = userEvent.setup();
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({
      ok: true,
      json: async () => formatsResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => projectResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => episodesResponse(),
    })
    .mockResolvedValueOnce(pipelineJsonResponse())
    .mockResolvedValueOnce(pipelineJsonResponse());
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await importDatasetForTest(user);
  expect(screen.queryByRole("button", { name: "Run selected episode" })).not.toBeInTheDocument();
  await user.click(await screen.findByRole("button", { name: "Run cleaning Pipeline" }));
  await user.click(await screen.findByRole("button", { name: "Rerun this episode" }));

  expect(fetch).toHaveBeenCalledWith(
    "/api/projects/project-1/pipeline/runs/stream",
    expect.objectContaining({
      method: "POST",
      body: expect.stringContaining('"episode_indexes":[0]'),
    }),
  );
});

test("syncs VLM settings from the panel after a project is open", async () => {
  const user = userEvent.setup();
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({
      ok: true,
      json: async () => formatsResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => projectResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => episodesResponse(),
    })
    .mockResolvedValue({
      ok: true,
      json: async () => ({
        enabled: true,
        provider: "OpenAI",
        model: "gpt-4o-mini",
        api_base_url: "http://localhost:11434/v1",
        prompt: "Return JSON. Task: {task}",
        sample_frames: 4,
      }),
    });
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await importDatasetForTest(user);
  await user.click(screen.getByRole("tab", { name: "VLM settings" }));
  await user.click(screen.getByLabelText("Enable VLM"));
  await user.clear(screen.getByLabelText("VLM API Base URL"));
  await user.type(screen.getByLabelText("VLM API Base URL"), "http://localhost:11434/v1");

  expect(fetch).toHaveBeenCalledWith(
    "/api/projects/project-1/vlm-settings",
    expect.objectContaining({
      method: "PATCH",
      body: expect.stringContaining('"api_base_url":"http://localhost:11434/v1"'),
    }),
  );
});

test("loads saved VLM settings into the panel without exposing the API key", async () => {
  const user = userEvent.setup();
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({
      ok: true,
      json: async () => formatsResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => projectResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => episodesResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => ({
        enabled: true,
        provider: "OpenAI",
        model: "qwen-vl-max",
        api_base_url: "https://dashscope.aliyuncs.com/compatible-mode/v1",
        api_key_configured: true,
        prompt: "Strictly review task completion: {task}",
        sample_frames: 8,
      }),
    });
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await importDatasetForTest(user);
  await user.click(screen.getByRole("tab", { name: "VLM settings" }));

  expect(await screen.findByDisplayValue("qwen-vl-max")).toBeInTheDocument();
  expect(screen.getByDisplayValue("https://dashscope.aliyuncs.com/compatible-mode/v1")).toBeInTheDocument();
  expect(screen.getByDisplayValue("Strictly review task completion: {task}")).toBeInTheDocument();
  expect(screen.getByLabelText("VLM Sample Frames")).toHaveValue(8);
  expect(screen.getByText("API key configured")).toBeInTheDocument();
  expect(screen.getByLabelText("VLM API Key")).toHaveValue("");
  expect(screen.queryByDisplayValue("secret-key")).not.toBeInTheDocument();
});

test("reloads saved VLM settings after a local edit has been saved", async () => {
  const user = userEvent.setup();
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({
      ok: true,
      json: async () => formatsResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => projectResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => episodesResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => savedVlmSettingsResponse({ model: "initial-model" }),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => savedVlmSettingsResponse({ model: "edited-model" }),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => savedVlmSettingsResponse({ model: "server-reloaded-model" }),
    });
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await importDatasetForTest(user);
  await user.click(screen.getByRole("tab", { name: "VLM settings" }));
  expect(await screen.findByDisplayValue("initial-model")).toBeInTheDocument();

  fireEvent.change(screen.getByLabelText("VLM model"), { target: { value: "edited-model" } });
  await waitFor(() =>
    { expect(fetch).toHaveBeenCalledWith(
      "/api/projects/project-1/vlm-settings",
      expect.objectContaining({
        method: "PATCH",
        body: expect.stringContaining('"model":"edited-model"'),
      }),
    ); },
  );

  await user.click(screen.getByRole("tab", { name: "Dataset QC" }));
  await user.click(screen.getByRole("tab", { name: "VLM settings" }));

  expect(await screen.findByDisplayValue("server-reloaded-model")).toBeInTheDocument();
});

test("shows three quality findings and can rerun the selected episode", async () => {
  const user = userEvent.setup();
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({
      ok: true,
      json: async () => formatsResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => projectResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => episodesResponse(),
    })
    .mockResolvedValueOnce(pipelineJsonResponse())
    .mockResolvedValueOnce(pipelineJsonResponse());
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await importDatasetForTest(user);
  await user.click(await screen.findByRole("button", { name: "Run cleaning Pipeline" }));

  expect(await screen.findByText("3 issues found")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Rerun this episode" }));

  expect(fetch).toHaveBeenCalledWith(
    "/api/projects/project-1/pipeline/runs/stream",
    expect.objectContaining({
      method: "POST",
      body: expect.stringContaining('"episode_indexes":[0]'),
    }),
  );
});

test("shows the selected episode ready-to-build view after running the pipeline", async () => {
  const user = userEvent.setup();
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValueOnce({
        ok: true,
        json: async () => formatsResponse(),
      })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => projectResponse({ total_episodes: 3 }),
      })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => episodesResponse(),
      })
      .mockResolvedValueOnce(pipelineJsonResponse()),
  );
  renderApp();

  await importDatasetForTest(user);
  await user.click(await screen.findByRole("button", { name: "Run cleaning Pipeline" }));

  expect(await screen.findByRole("heading", { name: "Episode 000000" })).toBeInTheDocument();
  expect(await screen.findByRole("heading", { name: "Cleaning Report" })).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "Rerun replay is ready to build" })).not.toBeInTheDocument();

  const viewerStage = document.querySelector(".viewer-stage");
  expect(viewerStage).not.toBeNull();
  expect(viewerStage).toHaveClass("viewer-stage-scroll");
  expect(viewerStage?.querySelector(".cleaning-report-dashboard")).not.toBeNull();
  expect(document.querySelector(".quality-panel")).toBeNull();
  await user.click(screen.getByRole("button", { name: "Inspect episodes" }));
  expect(await screen.findByRole("heading", { name: "Rerun replay is ready to build" })).toBeInTheDocument();
  expect(document.querySelector(".quality-panel")).not.toBeNull();
});

test("selecting an episode shows the ready-to-build placeholder without auto-building the replay", async () => {
  const user = userEvent.setup();
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({ ok: true, json: async () => formatsResponse() })
    .mockResolvedValueOnce({ ok: true, json: async () => projectResponse({ total_episodes: 3 }) })
    .mockResolvedValueOnce({ ok: true, json: async () => episodesResponse() })
    .mockResolvedValueOnce(pipelineJsonResponse());
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await importDatasetForTest(user);
  await user.click(await screen.findByRole("button", { name: "Run cleaning Pipeline" }));
  expect(await screen.findByRole("heading", { name: "Cleaning Report" })).toBeInTheDocument();

  const episodePanel = document.querySelector(".episode-panel");
  expect(episodePanel).not.toBeNull();
  await user.click(within(episodePanel as HTMLElement).getByRole("button", { name: /#000001/ }));

  expect(await screen.findByRole("heading", { name: "Episode 000001" })).toBeInTheDocument();
  expect(await screen.findByRole("heading", { name: "Rerun replay is ready to build" })).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "Cleaning summary" })).not.toBeInTheDocument();
  expect(fetch).not.toHaveBeenCalledWith(
    "/api/projects/project-1/episodes/1/recording",
    expect.objectContaining({ method: "POST" }),
  );
});

test("keeps the ready-to-build placeholder visible while replay is building", async () => {
  const user = userEvent.setup();
  let resolveRecording: ((value: { ok: true; json: () => Promise<{ recording_url: string }> }) => void) | null = null;
  const recordingResponse = new Promise<{ ok: true; json: () => Promise<{ recording_url: string }> }>((resolve) => {
    resolveRecording = resolve;
  });
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({ ok: true, json: async () => formatsResponse() })
    .mockResolvedValueOnce({ ok: true, json: async () => projectResponse() })
    .mockResolvedValueOnce({ ok: true, json: async () => episodesResponse() })
    .mockResolvedValueOnce(pipelineJsonResponse())
    .mockReturnValueOnce(recordingResponse);
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await importDatasetForTest(user);
  await user.click(await screen.findByRole("button", { name: "Run cleaning Pipeline" }));
  await user.click(await screen.findByRole("button", { name: "Replay in Rerun" }));

  expect(await screen.findByRole("button", { name: "Building replay..." })).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Rerun replay is ready to build" })).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "Cleaning summary" })).not.toBeInTheDocument();
  expect(resolveRecording).not.toBeNull();
  resolveRecording!({ ok: true, json: async () => ({ recording_url: "/api/artifacts/episode-000000.rrd" }) });
});

test("warms the recording for the selected episode in the background without building it", async () => {
  const user = userEvent.setup();
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({ ok: true, json: async () => formatsResponse() })
    .mockResolvedValueOnce({ ok: true, json: async () => projectResponse() })
    .mockResolvedValueOnce({ ok: true, json: async () => episodesResponse() })
    .mockResolvedValueOnce({ ok: true, json: async () => ({ status: "warmed" }) });
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await importDatasetForTest(user);

  const episodePanel = document.querySelector(".episode-panel");
  expect(episodePanel).not.toBeNull();
  await user.click(within(episodePanel as HTMLElement).getByRole("button", { name: /Episode 000000/ }));

  await waitFor(() =>
    { expect(fetch).toHaveBeenCalledWith(
      "/api/projects/project-1/episodes/0/recording/warm",
      expect.objectContaining({ method: "POST" }),
    ); },
  );
  expect(await screen.findByRole("heading", { name: "Rerun replay is ready to build" })).toBeInTheDocument();
  expect(fetch).not.toHaveBeenCalledWith(
    "/api/projects/project-1/episodes/0/recording",
    expect.objectContaining({ method: "POST" }),
  );
});

test("offers verification for every episode regardless of its automatic status", async () => {
  const user = userEvent.setup();
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValueOnce({
        ok: true,
        json: async () => formatsResponse(),
      })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => projectResponse(),
      })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => episodesResponse(),
      })
      .mockResolvedValueOnce(pipelineJsonResponse())
      // 选中一集就会去预热 replay; 不给回应的话 mutation 直接抛错, 界面会在点击
      // 尚未收尾时重渲染, 把按钮从脚下抽走。
      .mockResolvedValueOnce({ ok: true, json: async () => ({ status: "warmed" }) })
      .mockResolvedValueOnce({ ok: true, json: async () => ({ status: "warmed" }) }),
  );
  renderApp();

  await importDatasetForTest(user);
  await user.click(await screen.findByRole("button", { name: "Run cleaning Pipeline" }));
  // 选集会让整份列表重渲染, user-event 的指针序列追不上换掉的节点; 这里用同步点击。
  fireEvent.click((await screen.findAllByRole("button", { name: /#000002/ }))[0]);

  // 自动通过也一样要人核验: 审核阶段看的是留痕, 不是 score。
  expect(screen.getByRole("button", { name: "Verify" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Reject" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();

  fireEvent.click(screen.getAllByRole("button", { name: /#000001/ })[0]);

  // 自动剔除的集也留一条核验入口 —— 人可能不同意自动判定。
  expect(screen.getByRole("button", { name: "Verify" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
});

test("gates the filter detail quality panel on the review stage", async () => {
  const user = userEvent.setup();
  const summary = cleaningSummary();
  // 第 2 集已经过核验, 所以它的面板该给「批准」而不是「核验」。
  summary.results[2] = {
    ...summary.results[2],
    review: reviewTrail({
      verification: {
        action: "verify",
        actor: { uuid: null, name: null, email: null, role: null, anonymous: true },
        at: "2026-09-22T12:00:00Z",
        note: null,
      },
      stage: "verified",
    }),
  };
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({
      ok: true,
      json: async () => formatsResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => projectResponse(),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => episodesResponse(),
    })
    .mockResolvedValueOnce(pipelineJsonResponse(summary))
    .mockResolvedValueOnce({
      ok: true,
      json: async () => filterDetailResponse("visual_quality"),
    })
    .mockResolvedValueOnce({ ok: true, json: async () => ({ status: "warmed" }) })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => filterDetailResponse("visual_quality"),
    });
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await importDatasetForTest(user);
  await user.click(await screen.findByRole("button", { name: "Run cleaning Pipeline" }));
  await user.click(await screen.findByRole("button", { name: "Visual quality" }));

  let qualityPanel = document.querySelector(".quality-panel");
  expect(qualityPanel).not.toBeNull();
  expect(within(qualityPanel as HTMLElement).getByRole("button", { name: "Verify" })).toBeInTheDocument();
  expect(within(qualityPanel as HTMLElement).getByRole("button", { name: "Reject" })).toBeInTheDocument();
  expect(within(qualityPanel as HTMLElement).queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();

  await user.click(screen.getAllByRole("button", { name: /#000002/ })[0]);
  await user.click(await screen.findByRole("button", { name: "Visual quality" }));

  // 核验过的那一集, 面板上不该再出现「核验」。
  qualityPanel = document.querySelector(".quality-panel");
  expect(qualityPanel).not.toBeNull();
  expect(within(qualityPanel as HTMLElement).getByRole("button", { name: "Approve" })).toBeInTheDocument();
  expect(within(qualityPanel as HTMLElement).queryByRole("button", { name: "Verify" })).not.toBeInTheDocument();
  expect(within(qualityPanel as HTMLElement).getByRole("button", { name: "Reject" })).toBeInTheDocument();
});

test("renders a progress line on the Run cleaning Pipeline button while streaming", async () => {
  const user = userEvent.setup();
  const encoder = new TextEncoder();
  const controllerReference: {
    current: ReadableStreamDefaultController<Uint8Array> | null;
  } = { current: null };
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      controllerReference.current = controller;
      controller.enqueue(
        encoder.encode(
          `event: progress\ndata: ${JSON.stringify({ phase: "filters", completed: 3, total: 6 })}\n\n`,
        ),
      );
    },
  });
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({ ok: true, json: async () => formatsResponse() })
    .mockResolvedValueOnce({ ok: true, json: async () => projectResponse() })
    .mockResolvedValueOnce({ ok: true, json: async () => episodesResponse() })
    .mockResolvedValueOnce({ ok: true, body: stream });
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await importDatasetForTest(user);
  await user.click(await screen.findByRole("button", { name: "Run cleaning Pipeline" }));

  const button = document.querySelector(".viewer-toolbar .actions .has-progress")!;
  await waitFor(() => { expect(button.textContent).toContain("Cleaning"); });
  const line = button.querySelector(".button-progress-line");
  expect(line).not.toBeNull();
  await waitFor(() => { expect(line).toHaveStyle({ left: "25%" }); });

  controllerReference.current?.enqueue(
    encoder.encode(
      `event: progress\ndata: ${JSON.stringify({ phase: "cleaning", completed: 1, total: 3 })}\n\n`,
    ),
  );
  await waitFor(() => { expect(line).toHaveStyle({ left: "67%" }); });

  controllerReference.current?.enqueue(
    encoder.encode(
      `event: done\ndata: ${JSON.stringify({
        cleaning: { run_id: "run-1", status: "succeeded", summary: cleaningSummary() },
        filters: filterRunResponse(),
      })}\n\n`,
    ),
  );
  controllerReference.current?.close();

  await screen.findByRole("button", { name: "Run cleaning Pipeline" });
  expect(button.querySelector(".button-progress-line")).toBeNull();
});

test("disables importing another dataset while cleaning is running", async () => {
  const user = userEvent.setup();
  const stream = new ReadableStream<Uint8Array>();
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({ ok: true, json: async () => formatsResponse() })
    .mockResolvedValueOnce({ ok: true, json: async () => projectResponse() })
    .mockResolvedValueOnce({ ok: true, json: async () => episodesResponse() })
    .mockResolvedValueOnce({ ok: true, body: stream });
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await importDatasetForTest(user);
  await user.click(await screen.findByRole("button", { name: "Run cleaning Pipeline" }));

  // 导入成功后页面会跳到「数据集质检」，导入表单要切回去才看得到。
  await user.click(screen.getByRole("tab", { name: "Import dataset" }));
  expect(screen.getByRole("button", { name: "Import dataset" })).toBeDisabled();
});

test("shows dataset cleaning progress without making both cleaning buttons identical", async () => {
  const user = userEvent.setup();
  const encoder = new TextEncoder();
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      controller.enqueue(
        encoder.encode(
          `event: progress\ndata: ${JSON.stringify({ phase: "filters", completed: 1, total: 4 })}\n\n`,
        ),
      );
    },
  });
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({ ok: true, json: async () => formatsResponse() })
    .mockResolvedValueOnce({ ok: true, json: async () => projectResponse() })
    .mockResolvedValueOnce({ ok: true, json: async () => episodesResponse() })
    .mockResolvedValueOnce({ ok: true, body: stream });
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await importDatasetForTest(user);
  await user.click(await screen.findByRole("button", { name: "Run cleaning Pipeline" }));

  expect(await screen.findByRole("button", { name: /Cleaning dataset/ })).toBeDisabled();
  expect(screen.queryByRole("button", { name: "Run selected episode" })).not.toBeInTheDocument();
  expect(await screen.findByText("Cleaning 13%")).toBeInTheDocument();
});

test("uses the right panel as the only selected episode cleaning entry point while rerunning", async () => {
  const user = userEvent.setup();
  const encoder = new TextEncoder();
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      controller.enqueue(
        encoder.encode(
          `event: progress\ndata: ${JSON.stringify({ phase: "cleaning", completed: 1, total: 1 })}\n\n`,
        ),
      );
    },
  });
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({ ok: true, json: async () => formatsResponse() })
    .mockResolvedValueOnce({ ok: true, json: async () => projectResponse() })
    .mockResolvedValueOnce({ ok: true, json: async () => episodesResponse() })
    .mockResolvedValueOnce(pipelineJsonResponse())
    .mockResolvedValueOnce({ ok: true, body: stream });
  vi.stubGlobal("fetch", fetch);
  renderApp();

  await importDatasetForTest(user);
  expect(screen.queryByRole("button", { name: "Run selected episode" })).not.toBeInTheDocument();
  await user.click(await screen.findByRole("button", { name: "Run cleaning Pipeline" }));
  await user.click(await screen.findByRole("button", { name: "Rerun this episode" }));

  expect(await screen.findByRole("button", { name: "Cleaning selected..." })).toBeDisabled();
  expect(screen.getByRole("button", { name: "Run cleaning Pipeline" })).toBeDisabled();
});

/** 这些用例自带 URL 参数与按 URL 分发的 fetch:App 的默认页是「数据集质检」、默认语言是
 * zh,而本文件多数用例假定「导入页为默认 + 英文文案」,直接复用会踩到那批既有红灯。 */
function jsonResponse(data: unknown) {
  return { ok: true, status: 200, json: async () => data };
}

const SAMPLES_DIR = "/home/ubuntu/rslstudio-data.bak/datasets";

test("the import page picks a dataset path from the server folder browser", async () => {
  const user = userEvent.setup();
  installRouteFetch();
  renderApp();

  await user.click(screen.getByRole("button", { name: "Browse server folders" }));

  // 一级: 数据目录下的数据集, 目录点进去而不是被选中。
  const samples = await screen.findByRole("list", { name: "Browse server folders" });
  await user.click(within(samples).getByRole("button", { name: /private_arm_demo/ }));
  expect(screen.getByLabelText("Dataset path")).toHaveValue("");

  // 二级: 文件本身就是可用的数据集根, 点一下直接选中并收起面板。
  const inside = await screen.findByRole("list", { name: "Browse server folders" });
  await user.click(within(inside).getByRole("button", { name: /traj_000\.hdf5/ }));

  expect(screen.getByLabelText("Dataset path")).toHaveValue(`${SAMPLES_DIR}/private_arm_demo/traj_000.hdf5`);
  expect(screen.queryByRole("list", { name: "Browse server folders" })).not.toBeInTheDocument();
});

function installRouteFetch() {
  const mock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = (init?.method ?? "GET").toUpperCase();
    if (url.includes("/api/formats")) return jsonResponse(formatsResponse());
    if (url.includes("/api/dataset-paths")) return jsonResponse([]);
    if (url.includes("/api/fs/list")) {
      if (url.includes("private_arm_demo")) {
        return jsonResponse({
          path: `${SAMPLES_DIR}/private_arm_demo`,
          parent: SAMPLES_DIR,
          entries: [
            {
              name: "traj_000.hdf5",
              path: `${SAMPLES_DIR}/private_arm_demo/traj_000.hdf5`,
              kind: "hdf5",
              size_bytes: 13_408,
              has_fieldmap: false,
            },
          ],
          truncated: false,
        });
      }
      return jsonResponse({
        path: SAMPLES_DIR,
        parent: "/home/ubuntu/rslstudio-data.bak",
        entries: [
          {
            name: "private_arm_demo",
            path: `${SAMPLES_DIR}/private_arm_demo`,
            kind: "dir",
            size_bytes: 0,
            has_fieldmap: false,
          },
        ],
        truncated: false,
      });
    }
    if (url.includes("/pipeline/runs/stream")) {
      return jsonResponse({
        cleaning: { run_id: "run-1", status: "succeeded", summary: cleaningSummary() },
        filters: filterRunResponse(),
      });
    }
    if (url.includes("/report-signals")) return jsonResponse(reportSignalsResponse(0, "left_gripper"));
    if (/\/filters\/[a-z_]+\/episodes\/\d+$/.test(url)) return jsonResponse(filterDetailResponse("visual_quality"));
    if (/\/episodes\/\d+\/recording\/warm$/.test(url)) return jsonResponse({ status: "warmed" });
    if (/\/episodes\/\d+\/recording$/.test(url) && method === "POST") {
      return jsonResponse({ recording_url: "/api/artifacts/episode-000000.rrd" });
    }
    if (url.includes("/vlm-settings")) return jsonResponse(savedVlmSettingsResponse());
    if (url.includes('/episodes?')) return jsonResponse(episodesResponse());
    if (url.endsWith("/api/projects") && method === "POST") {
      return jsonResponse(projectResponse({ total_episodes: 3 }));
    }
    return jsonResponse({});
  });
  vi.stubGlobal("fetch", mock);
  return mock;
}

async function runPipelineIntoReportMode(user: ReturnType<typeof userEvent.setup>) {
  await importDatasetForTest(user);
  await user.click(await screen.findByRole("button", { name: "Run cleaning Pipeline" }));
  expect(await screen.findByRole("heading", { name: "Cleaning Report" })).toBeInTheDocument();
}

function projectResponse(
  overrides: Partial<{
    format: string;
    version: string;
    total_episodes: number;
    total_frames: number;
    robot_type: string;
    features: Record<string, unknown>;
    filter_config: ReturnType<typeof configuredFilterConfigResponse>;
  }> = {},
) {
  return {
    id: "project-1",
    dataset: {
      path: "/tmp/pusht",
      format: overrides.format ?? "lerobot",
      version: overrides.version ?? "v3.0",
      total_episodes: overrides.total_episodes ?? 206,
      total_frames: overrides.total_frames ?? 25_650,
      fps: 10,
      robot_type: overrides.robot_type ?? "unknown",
      video_keys: ["observation.image"],
      scalar_keys: ["observation.state", "action"],
      features: overrides.features ?? {},
    },
    ...(overrides.filter_config ? { filter_config: overrides.filter_config } : {}),
  };
}

function configuredFilterConfigResponse() {
  return {
    gripper_indices: [],
    enabled_filter_stages: [
      "visual_quality",
      "sudden_change",
      "state_action_alignment",
      "extreme_value",
      "kinematic_consistency",
      "metadata_completeness",
    ],
    visual_quality: {
      sample_fps: 2,
      max_frames_per_video: 48,
      max_parallel_video_decodes: 2,
      sample_width: 320,
      sample_height: 240,
      blur_laplacian_threshold: 18,
      dark_mean_threshold: 35,
      bright_mean_threshold: 245,
      dark_global_mean_threshold: 85,
      dark_global_p75_threshold: 120,
      bright_global_mean_threshold: 155,
      bright_global_p75_threshold: 185,
      low_contrast_std_threshold: 12,
      freeze_mse_threshold: 1,
      freeze_min_run: 4,
    },
    kinematics: {
      urdf_path: "/tmp/test_robot.urdf",
      end_effector_link: "tool0",
      joint_names: ["joint0", "joint1"],
      joint_state_indices: [0, 1],
      eef_position_indices: [0, 1, 2],
      position_tolerance: 0.05,
      resolve_tcp_offset: true,
    },
    time_sync: {
      timestamp_jitter_seconds: 0.01,
      timestamp_jitter_ratio: 0.25,
      duration_tolerance_seconds: 0.1,
      video_boundary_tolerance_seconds: 0.1,
    },
    metadata_completeness: {
      require_task_description: true,
      require_camera_streams: true,
      require_action: true,
      require_observation_state: true,
      require_timestamps: true,
      min_episode_frames: 2,
      require_monotonic_timestamps: true,
    },
  };
}

function savedVlmSettingsResponse(overrides: Partial<{ model: string }> = {}) {
  return {
    enabled: true,
    provider: "OpenAI",
    model: overrides.model ?? "qwen-vl-max",
    api_base_url: "https://dashscope.aliyuncs.com/compatible-mode/v1",
    api_key_configured: true,
    prompt: "Strictly review task completion: {task}",
    sample_frames: 8,
  };
}

test("model training is its own topbar tab and ?page=training routes to it", async () => {
  // 页签是四处改动的合成结果: RdsPage 联合类型、RDS_PAGES 白名单、nav 按钮、渲染链。
  // 少改一处都不会报错, 只是点了没反应 —— 所以这里从 URL 参数一路验到页面内容。
  globalThis.history.replaceState({}, "", "/?page=training&lang=en");
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string | URL) => {
      const path = String(url).split("?")[0];
      const body = path.endsWith("/api/training/gpus")
        ? [
            {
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
            },
          ]
        : path.endsWith("/api/training/configs")
          ? [{ config_id: "robotwin_local_lora50", path: "/repo/configs/x.yaml" }]
          : path.endsWith("/api/training/jobs")
            ? []
            : formatsResponse();
      return { ok: true, status: 200, statusText: "OK", json: async () => body } as Response;
    }),
  );
  renderApp();

  const tab = await screen.findByRole("tab", { name: "Model training" });
  expect(tab).toHaveAttribute("aria-selected", "true");
  expect(await screen.findByText("GPU1")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Start training" })).toBeInTheDocument();
  expect(screen.getByText("No training job has been created yet.")).toBeInTheDocument();
});

test("an unknown ?page= still falls back to the QC page", async () => {
  globalThis.history.replaceState({}, "", "/?page=training-typo&lang=en");
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => formatsResponse() }),
  );
  renderApp();

  expect(await screen.findByRole("tab", { name: "Dataset QC" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
});

function formatsResponse() {
  return [
    { id: "lerobot_v3", label: "LeRobot v3", profile: "lerobot", can_import: true, can_export: true },
    { id: "act_hdf5", label: "ACT HDF5", profile: "hdf5", can_import: true, can_export: true },
    { id: "robomimic_hdf5", label: "robomimic HDF5", profile: "hdf5", can_import: true, can_export: true },
    { id: "umi_zarr", label: "UMI Zarr", profile: "zarr", can_import: true, can_export: true },
  ];
}

function episodesResponse() {
  return [
    {
      episode_index: 0,
      length: 161,
      duration_seconds: 16.1,
      tasks: ["Push the T-shaped block onto the T-shaped target."],
      data_file: "data/chunk-000/file-000.parquet",
      video_files: {},
      video_start_seconds: {},
      video_end_seconds: {},
    },
    {
      episode_index: 1,
      length: 120,
      duration_seconds: 12,
      tasks: ["Push the T-shaped block onto the T-shaped target."],
      subtasks: [
        {
          start_frame: 0,
          end_frame: 30,
          start_seconds: 0,
          end_seconds: 3,
          prompt: "Close the laptop.",
          skill: "Rotation",
          track: "default",
          is_mistake: false,
        },
      ],
      data_file: "data/chunk-000/file-000.parquet",
      video_files: {},
      video_start_seconds: {},
      video_end_seconds: {},
    },
    {
      episode_index: 2,
      length: 140,
      duration_seconds: 14,
      tasks: ["Push the T-shaped block onto the T-shaped target."],
      data_file: "data/chunk-000/file-000.parquet",
      video_files: {},
      video_start_seconds: {},
      video_end_seconds: {},
    },
  ];
}

function exportResult(episodeCount: number) {
  return {
    output_path: "/tmp/project-1-export",
    report_path: "/tmp/conversion_report.json",
    format: "act_hdf5",
    episode_count: episodeCount,
  };
}

function cleaningSummary() {
  return {
    total: 3,
    passed_count: 1,
    review_count: 1,
    excluded_count: 1,
    unscored_count: 0,
    config: {
      pass_threshold: 0.8,
      review_threshold: 0.6,
      overwrite_manual: false,
      vlm: {
        enabled: false,
        provider: "OpenAI",
        model: "gpt-4o-mini",
        api_base_url: null,
        prompt:
          "You are an automated robot episode evaluator. Return only JSON with success, score, and reason. Judge whether the task was successfully completed from the visual evidence.",
        sample_frames: 4,
      },
    },
    scorer_version: "quality-rules-v2",
    requires_rerun: false,
    previous_scorer_version: null as string | null,
    results: [
      {
        episode_index: 0,
        score: 0.72,
        data_quality_score: 0.72,
        task_success_score: null,
        status: "review",
        source: "auto",
        per_attribute_scores: {
          visual_clarity: 0.9,
          smoothness: 0.7,
          runtime: 0.62,
        },
        findings: [
          { code: "blur", severity: "warn", message: "Wrist camera freeze around 3.2s." },
          { code: "time_sync", severity: "warn", message: "RGB / state offset is around 67ms." },
          { code: "action_jump", severity: "warn", message: "Action has a jump near the start." },
        ],
        review_note: null,
        review: null as EpisodeReview | null,
        updated_at: "2026-06-24T00:00:00Z",
      },
      {
        episode_index: 1,
        score: 0.41,
        data_quality_score: 0.41,
        task_success_score: null,
        status: "excluded",
        source: "auto",
        per_attribute_scores: { smoothness: 0.41 },
        findings: [
          { code: "blur", severity: "warn", message: "Wrist camera freeze around 3.2s." },
          { code: "time_sync", severity: "warn", message: "RGB / state offset is around 67ms." },
          { code: "vlm_failed", severity: "warn", message: "VLM semantic check failed." },
        ],
        review_note: null,
        review: null as EpisodeReview | null,
        updated_at: "2026-06-24T00:00:00Z",
      },
      {
        episode_index: 2,
        score: 0.96,
        data_quality_score: 0.96,
        task_success_score: null,
        status: "passed",
        source: "auto",
        per_attribute_scores: { smoothness: 0.96 },
        findings: [],
        review_note: null,
        review: null as EpisodeReview | null,
        updated_at: "2026-06-24T00:00:00Z",
      },
    ],
  };
}

/** 两段式审核的留痕对象。用来构造「已核验」「已批准」这些中间状态。 */
function reviewTrail(overrides: Partial<EpisodeReview> = {}): EpisodeReview {
  return {
    verification: null,
    approval: null,
    manual: null,
    stage: "pending",
    rejected_at: null,
    ...overrides,
  };
}

function filterSummaryResponse() {
  const passed = { count: 0, status: "passed", skipped_reason: null };
  const review = { count: 1, status: "review", skipped_reason: null };
  return {
    dataset_path: "/tmp/pusht",
    total_episodes: 3,
    total_frames: 421,
    stages: [
      { id: "visual_quality", label: "Visual quality", count: 1, status: "review", skipped_reason: null },
      { id: "sudden_change", label: "Sudden change", count: 1, status: "review", skipped_reason: null },
      { id: "state_action_alignment", label: "Time sync", count: 0, status: "passed", skipped_reason: null },
      { id: "extreme_value", label: "Extreme value", count: 0, status: "passed", skipped_reason: null },
      { id: "kinematic_consistency", label: "Kinematic consistency", count: 0, status: "passed", skipped_reason: null },
      { id: "orientation_alignment", label: "Orientation alignment", count: 0, status: "passed", skipped_reason: null },
      { id: "metadata_completeness", label: "Metadata completeness", count: 0, status: "passed", skipped_reason: null },
    ],
    episodes: [
      {
        episode_index: 0,
        stage_status: {
          visual_quality: passed,
          sudden_change: passed,
          state_action_alignment: passed,
          extreme_value: passed,
          kinematic_consistency: passed,
          orientation_alignment: passed,
          metadata_completeness: passed,
        },
      },
      {
        episode_index: 1,
        stage_status: {
          visual_quality: review,
          sudden_change: review,
          state_action_alignment: passed,
          extreme_value: passed,
          kinematic_consistency: passed,
          orientation_alignment: passed,
          metadata_completeness: passed,
        },
      },
      {
        episode_index: 2,
        stage_status: {
          visual_quality: passed,
          sudden_change: passed,
          state_action_alignment: passed,
          extreme_value: passed,
          kinematic_consistency: passed,
          orientation_alignment: passed,
          metadata_completeness: passed,
        },
      },
    ],
  };
}

function filterRunResponse() {
  return {
    run_id: "filter-run-1",
    status: "succeeded",
    summary: filterSummaryResponse(),
  };
}

function pipelineJsonResponse(
  cleaning: ReturnType<typeof cleaningSummary> = cleaningSummary(),
  filters: ReturnType<typeof filterRunResponse> = filterRunResponse(),
) {
  return {
    ok: true,
    json: async () => ({
      cleaning: { run_id: "run-1", status: "succeeded", summary: cleaning },
      filters,
    }),
  };
}

function reportSignalsResponse(episodeIndex: number, label: string) {
  return {
    episode_index: episodeIndex,
    gripper_series: [
      {
        label,
        dimension_index: 6,
        points: [
          { timestamp: 0, value: 0.1 },
          { timestamp: 1, value: 0.8 },
        ],
      },
    ],
    episode_durations: [
      { episode_index: 0, duration_seconds: 1 },
      { episode_index: 1, duration_seconds: 2 },
      { episode_index: 2, duration_seconds: 3 },
    ],
    mean_episode_duration_seconds: 2,
    gripper_unavailable_reason: null,
  };
}

function filterDetailResponse(
  stageId: "visual_quality" | "extreme_value" | "kinematic_consistency" | "state_action_alignment",
) {
  if (stageId === "visual_quality") {
    return {
      stage_id: "visual_quality",
      episode_index: 0,
      title: "Visual quality",
      status: "passed",
      series: {
        "observation.images.cam_high:sharpness": [24.1, 18.2, 8.5],
        "observation.images.cam_high:brightness": [120, 119, 118],
        "observation.images.cam_high:contrast": [32, 30, 8],
      },
      thresholds: {
        visual_quality: {
          blur_laplacian: 18,
          dark_mean: 25,
          bright_mean: 235,
          dark_global_mean: 85,
          dark_global_p75: 120,
          bright_global_mean: 155,
          bright_global_p75: 185,
          low_contrast_std: 12,
          freeze_mse: 1,
        },
      },
      table_rows: [
        {
          camera: "cam_high",
          frame: 2,
          timestamp: 1,
          issue: "blur",
          value: 8.5,
          threshold: 18,
        },
      ],
      parameters: { sample_fps: 2, max_frames_per_video: 48 },
      findings: [{ code: "visual_quality", severity: "warn", message: "Detected visual quality issue(s). blur: 1" }],
      skipped_reason: null,
      visual_quality: {
        sampled_frame_count: 48,
        camera_count: 1,
        issue_sample_count: 1,
        affected_camera_count: 1,
        episode_frame_count: 1100,
        episode_duration_seconds: 22,
        incidents: [
          {
            id: "cam_high:blur:2:2",
            camera: "cam_high",
            issue: "blur",
            start_frame: 2,
            end_frame: 2,
            start_timestamp: 1,
            end_timestamp: 1,
            sample_count: 1,
            worst_value: 8.5,
            threshold: 18,
            representative_frames: [{ frame: 2, timestamp: 1 }],
          },
        ],
        metrics: {
          cam_high: [
            { frame: 0, timestamp: 0, sharpness: 24.1, brightness: 120, contrast: 32 },
            { frame: 2, timestamp: 1, sharpness: 8.5, brightness: 118, contrast: 8 },
          ],
        },
      },
    };
  }
  if (stageId === "kinematic_consistency") {
    return {
      stage_id: "kinematic_consistency",
      episode_index: 0,
      title: "Kinematic consistency",
      status: "skipped",
      series: {},
      thresholds: {},
      table_rows: [],
      parameters: {
        urdf_path: null,
        end_effector_link: null,
        joint_names: [],
        joint_state_indices: [],
        eef_position_indices: [],
      },
      findings: [{ code: "backend_missing", severity: "warn", message: "Pinocchio not installed; kinematic consistency unavailable." }],
      skipped_reason: "backend_missing",
    };
  }
  if (stageId === "state_action_alignment") {
    return {
      stage_id: "state_action_alignment",
      episode_index: 0,
      title: "Time sync",
      status: "review",
      series: {
        timestamp_delta: [0.1, 0.25, 0.1],
      },
      thresholds: {
        time_sync: {
          timestamp_jitter_seconds: 0.01,
          timestamp_jitter_ratio: 0.25,
          duration_tolerance_seconds: 0.1,
          video_boundary_tolerance_seconds: 0.1,
        },
      },
      table_rows: [
        {
          issue: "timestamp_gap",
          frame: 2,
          camera: null,
          value: 0.25,
          expected: 0.1,
          delta: 0.15,
          threshold: 0.025,
        },
      ],
      parameters: {
        timestamp_jitter_seconds: 0.01,
        timestamp_jitter_ratio: 0.25,
        duration_tolerance_seconds: 0.1,
        video_boundary_tolerance_seconds: 0.1,
      },
      findings: [
        {
          code: "state_action_alignment",
          severity: "warn",
          message: "Detected timestamp synchronization issue(s). Count: 1",
        },
      ],
      skipped_reason: null,
    };
  }
  return {
    stage_id: "extreme_value",
    episode_index: 0,
    title: "Extreme value",
    status: "review",
    series: {
      "state[0]": [0, 0.2, 0.4, 1.2],
      "action[0]": [0, 0.1, 0.5, 1.4],
    },
    thresholds: {
      "state[0]": { q01: -0.2, q99: 1, low: -0.5, high: 1.3 },
    },
    table_rows: [{ frame: 12, dimension: "state[0]", value: 1.5, low: -0.5, high: 1.3, gripper_exempt: false }],
    parameters: { alpha: 0.5, q01: 0.01, q99: 0.99, gripper_exempt: [6, 13] },
    findings: [{ code: "extreme_value", severity: "warn", message: "Detected out-of-bounds frames. Count: 1" }],
    skipped_reason: null,
  };
}

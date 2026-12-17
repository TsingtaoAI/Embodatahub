# React 到 Vue 功能对照

此表记录迁移基线；“待验证”不代表已实现。React 源码位于 `apps/web/src/`，Vue 源码位于 `apps/web-vue/src/`。每次完成一项迁移时补充对应的 Vue 代码和验证证据。

| 功能与状态 | React 参考及请求 | Vue 状态与验证 |
| --- | --- | --- |
| 服务器路径输入、浏览目录、上级和面包屑、直接选择 HDF5、错误和焦点 | `PathPicker.tsx`、`DirectoryPickerDialog.tsx`、`PathPicker.test.tsx`；`listDirectory` | 已实现：`PathPicker.vue`、`DirectoryPickerDialog.vue`；`path-picker.test.ts` 覆盖文件选择、目录导航、Escape 和错误；焦点恢复仍需真实浏览器验证 |
| 批量扫描、统计、空结果、截断、CSV 与页面跳转 | `ScanPage.tsx`、`ScanAndFieldMap.test.tsx`；`scanDatasets` | 已实现：`ScanPage.vue`；`scan.test.ts`、`import-upload.test.ts` 覆盖扫描、错误和 CSV；跳转由 `App.vue` 传递路径 |
| HDF5 检查、已有或建议映射、glob/group、编辑保存和导入 | `FieldMapPage.tsx`、`ScanAndFieldMap.test.tsx`；`inspectDataset`、`saveFieldMap` | 已实现：`FieldMapPage.vue`；`field-map.test.ts` 覆盖已有/建议映射、两种布局及失败 |
| 已有数据集、格式、手动路径、文件与文件夹上传、拖放及进度 | `App.tsx` 导入页面；`listDatasetPaths`、`listFormats`、`uploadDataset`、`uploadFolder`、`importDataset` | 已实现：`ImportPage.vue`；`import.test.ts`、`import-upload.test.ts`、`upload.test.ts` 覆盖请求、拖放、文件夹、进度及失败 |
| 质检列表、搜索、状态目录、多选与筛选、独立规则启用和权重 | `App.tsx` 的 `EpisodeNavigation`、`SidebarFilters`；`App.test.tsx` | 已实现基础流程：`QualityPage.vue`、`EpisodeNavigation.vue`；`quality.test.ts`、`quality-review.test.ts`、`episode-navigation.test.ts` 覆盖搜索、分组及筛选独立性 |
| 数据集/单 episode 清理、规则及权重、流式进度、互斥与错误 | `App.tsx` 清理 mutation、`App.test.tsx`；`runPipelineStream` | 已实现：`useCleaning.ts`；`cleaning.test.ts`、`pipeline-stream.test.ts`、`quality-review.test.ts` 覆盖范围、进度与错误 |
| 视觉证据筛选、预览、指标图；极值、时间同步、方向、元数据及运动学详情 | `FilterDetailView` 等组件、`App.test.tsx`；`getFilterDetail` | 部分：`FilterDetail.vue`、`VisualQuality.vue`、`MetadataInspection.vue`；`filter-detail.test.ts` 覆盖视觉筛选和元数据；图形与真实数据仍需对照 |
| URDF 上传及运动学配置保存 | `KinematicConfigStrip`、`App.test.tsx`；`uploadKinematicsUrdf`、`saveFilterConfig` | 已实现：`KinematicsConfig.vue`；`kinematics.test.ts` 覆盖读取与保存字段 |
| 核验、审批、拒绝、审核记录、状态限制及下一条选择 | `ReviewActions`、`ReviewTrail`、`App.test.tsx`；`updateEpisodeDecision` | 已实现基础流程：`ReviewPanel.vue`；`review.test.ts`、`quality-review.test.ts` 覆盖阶段和选择联动；完整错误与审核留痕需端到端核对 |
| 录制预热、手动回放、时间轴与销毁 | `RerunViewer.tsx`、`RerunViewer.test.tsx`；`warmRecording`、`createRecording` | 部分：Vue 生命周期为 mock 测试；真实 WASM 加载未验证 |
| 清理报告、信号与时长图、下载、回到检查、拖动面板 | `CleaningReportDashboard`、图表组件、`App.test.tsx`；`getReportSignals` | 已实现：`CleaningReport.vue`、`SignalCharts.vue`；`cleaning-report.test.ts`、`quality.test.ts` 覆盖信号切换、下载和面板调整 |
| 当前、全部、筛选、勾选、通过、待复核和排除的导出范围；输出格式、路径、错误与 montage | `ExportPanel`、`App.test.tsx`；`exportDataset`、`createMontage` | 已实现：`ExportPanel.vue`、`useDatasetExport.ts`；`export.test.ts` 覆盖范围和请求；真实文件导出需端到端验证 |
| mission 选择、归档状态、勾选批量归档及单条强制归档 | `ArchivePanel`；`listProjectMissions`、`getArchiveState`、`setArchiveMission`、`archiveEpisodes` | 已实现：`ArchivePanel.vue`、`useArchive.ts`；`archive.test.ts` 覆盖 mission 恢复、项目上下文和失败结果 |
| VLM 加载和保存、密钥不回显、无本地修改时不覆盖 | `VlmSettingsPanel`、`App.test.tsx`；`getVlmSettings`、`saveVlmSettings` | 已实现：`VlmPage.vue`、`useVlmSettings.ts`；`vlm.test.ts` 覆盖密钥不回显及保存失败 |
| 时序对齐 JSON、配置、结果及错误，模型下载与移除 | `AlignmentPage.tsx`；`/api/alignment/*` | 已实现：`AlignmentPage.vue`；`alignment.test.ts` 覆盖时序结果及模型下载/移除 |
| 跨模态参数为本地状态；实际检查在清理流水线 | `AlignmentPage.tsx` cross-modal 区域；`multimodal_alignment` | 已保留为本地状态；不得误报控件已保存 |
| 修复优先级、未知规则及空状态 | `BenefitPage.tsx`、`BenefitPage.test.tsx`；`fetchBenefitReport` | 已实现：`BenefitPage.vue`；`benefit.test.ts` 覆盖排序行与未知规则 |
| GPU 状态、训练配置、创建、项目关联、日志、停止和删除 | `TrainingPage.tsx`、`TrainingPage.test.tsx`；`/api/training/*` | 已实现：`TrainingPage.vue`；`training.test.ts` 覆盖创建、日志、停止和删除 |
| 宿主 page/dataset/projectUuid/projectName/lang 参数、语言持久化和宿主消息 | `App.tsx`；`frontend/src/pages/robot-data-studio-page.vue` | 已接受差异：Vue 默认直挂模式通过 props 传参，不发送 `rds-ready`；`app-host.test.ts` 覆盖参数初始化并断言不发送握手。React iframe 握手保留，真实 iframe 环境待验证 |
| 认证过期刷新、API 路径、上传和流式错误、生产部署 | `api.ts`、Vite 和 nginx 配置 | 部分：`foundation.test.ts`、`pipeline-stream.test.ts` 覆盖认证与流式错误；实际部署仍待验证 |

## Rerun 浏览器试点（2026-12-10）

在独立 Vue Vite 服务上使用 Chromium headless 与软件 WebGPU，挂载真实 `RerunViewer.vue`；WASM 请求返回 HTTP 200，启动后画布存在且加载提示消失。切换录制地址后画布数量为 1，卸载组件后画布数量为 0，浏览器未报告未捕获异常。单元测试另覆盖地址切换、事件解绑与 `stop` 调用。试点使用占位录制地址；真实数据集播放及宿主 iframe 中的播放属于后续集成验收。

## Docker 静态资源与回退试点（2026-12-10）

分别以 `RDS_WEB_APP=web-vue` 和默认 React 目标构建独立镜像，并在临时容器检查 `/rds-app/` 入口及其 JS：两者均返回 HTTP 200。Vue 镜像中的 Rerun WASM 返回 `200 application/wasm`，主脚本返回 `200 application/javascript`。检查后临时容器自动删除。此试点验证静态入口和新旧镜像选择；API 鉴权、代理及 SSE 尚未通过公开 Nginx 与后端的组合环境验证。

# Robot Data Studio 使用教程

这份教程面向第一版 MVP：导入一个 LeRobot 数据集，选择 episode，用 Rerun 回放可视化，并导出 ACT 风格 HDF5。

## 1. 这个版本能做什么

当前版本已经跑通了完整链路：

- 导入本地 LeRobot v3 数据集
- 在前端查看数据集规模、episode 列表和基础信息
- 选择单个 episode 后生成 Rerun `.rrd` 记录文件
- 在网页里嵌入 Rerun WebViewer 回放 action、state 和视频
- 将单个 episode 导出为 ACT 风格 HDF5

第一版还不是完整清洗平台。清洗规则、数据质量评分、坐标系转换、多格式互转会作为后续模块接进来。

## 2. 环境准备

需要本机已有：

- Python 3.11+
- Node.js
- pnpm，或使用 Codex 自带的 pnpm 路径

如果你在 Codex 当前项目目录里操作，项目路径是：

```bash
/Users/peterxie/Desktop/data platform 
```

注意：这个目录名最后有一个空格。如果你手动 `cd`，建议复制上面的路径，或者后面把目录重命名掉。

## 3. 安装依赖

在项目根目录执行：

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
pnpm install
```

如果你执行 `pnpm` 时看到：

```text
zsh: command not found: pnpm
```

说明你的 shell 里没有全局 pnpm。任选一种方式解决：

方式 A：全局安装 pnpm，之后命令最短。

```bash
npm install -g pnpm
pnpm install
```

方式 B：不安装全局 pnpm，直接用 Codex 自带的 pnpm。

```bash
/Users/peterxie/.cache/codex-runtimes/codex-primary-runtime/dependencies/bin/pnpm install
```

安装完成后，Python 后端、测试工具、前端依赖都会准备好。

## 4. 下载 LeRobot 样例数据集

第一版默认使用 Hugging Face 上的 `lerobot/pusht` 样例数据。

执行：

```bash
.venv/bin/python scripts/download_sample.py
```

下载完成后，数据会放在：

```bash
data/samples/lerobot-pusht
```

当前已经验证过的数据规模是：

- LeRobot 版本：v3.0
- episodes：206
- frames：25,650
- fps：10
- 视频流：1 个，`observation.image`

## 5. 启动后端 API

打开一个终端，执行：

```bash
.venv/bin/uvicorn apps.api.main:app --reload --port 8000
```

默认后端地址：

```text
http://127.0.0.1:8000
```

如果启动成功，终端里会看到 Uvicorn 正在监听 `127.0.0.1:8000`。

## 6. 启动前端

再打开一个终端，执行：

```bash
pnpm dev:web
```

如果你没有全局 pnpm，用：

```bash
/Users/peterxie/.cache/codex-runtimes/codex-primary-runtime/dependencies/bin/pnpm dev:web
```

默认前端地址：

```text
http://127.0.0.1:5173
```

浏览器打开这个地址后，会看到 Robot Data Studio 的工作台页面。

## 7. 导入数据集

页面顶部有一个数据集路径输入框，默认已经填好：

```text
data/samples/lerobot-pusht
```

点击导入按钮后，前端会调用后端 API 索引数据集。

导入成功后，页面会展示类似信息：

- 数据集格式：LeRobot
- episode 数量
- frame 总数
- fps
- 视频 keys

左侧会出现 episode 列表。第一版建议先选择 `episode 0` 做验证。

## 8. 运行清洗 Pipeline

导入数据集后，点击页面工具栏里的 `运行清洗 Pipeline`。

后台会读取每个 episode 的 action、state、timestamp 和视频可用性，生成 cleanliness、steadiness、efficiency 三个确定性执行因子（缺失证据显示不可用及原因，不填充默认值），再与可用时的 VLM 任务成功分按固定策略融合为统一总分：`score = 0.7 * 确定性评分 + 0.3 * VLM 评分`；VLM 未启用、不可用或失败时回退为确定性评分，不编造 VLM 分数。左侧清洗规则面板可调整三个因子权重（默认均为 1.0，范围 0.25–3.0），原有各筛选阶段权重继续作为因子内部输入。

前端会把 episode 分成三个虚拟文件夹：

- 待审查：分数处在中间区间，建议人工复核
- 排除：质量分数较低，默认不进入后续清洗结果
- 通过：质量分数较高，可直接保留

关键完整性错误始终排除；VLM 失败不会自动通过，VLM 高分也不能把确定性未通过的 episode 提升为通过。当前评分器版本为 `quality-rules-v3`；旧版 `quality-rules-v2` 结果保持可读且不清空原分数，但会提示 `requires_rerun` 并记录 `previous_scorer_version`。旧结果没有三因子字段时界面显示“未记录/未评估”，不猜测数值。

评分契约、VLM 融合与缺失语义详见 `docs/EXECUTION_SCORING.md`。黄金集 Spearman 排名相关目标为 `>= 0.7`，但当前没有人工标注黄金集，评估报告 `docs/EXECUTION_SCORING_ACCEPTANCE.md` 明确记录为 `unavailable` / `unverified`，不宣称生产准确率或已达成该目标。

第一版不会复制、删除或改写源数据集。清洗状态保存在：

```bash
.rds-artifacts/projects/<project_id>/cleaning_state.json
```

选择待审查 episode 后，可以继续用 Rerun 回放，再在右侧 Quality Report 中点击 `通过` 或 `排除`。
人工决策会覆盖自动分桶，并在后续重新运行清洗时默认保留。

左侧 `搜索 / 筛选` 可以按 episode 编号或任务文本过滤列表，也可以勾选问题类型，例如模糊帧、
时间不同步、Action 跳变和 VLM 失败。右上角的 `VLM 设置` 可以直接设置 provider、model 和是否启用
VLM 检查；当前前端会把这些参数随清洗请求发送给本地 API，后续可在后端 scorer adapter 中接入真实 VLM。

## 9. 用 Rerun 回放 episode

选择一个 episode 后，点击 Rerun 回放按钮。

后台会做三件事：

1. 读取该 episode 的 parquet 数据
2. 生成 Rerun `.rrd` 文件
3. 把 `.rrd` 地址返回给前端

前端会把这个 `.rrd` 加载进 Rerun WebViewer。正常情况下，你会在页面里看到：

- action 曲线
- state 曲线
- 时间轴
- 视频实体
- Rerun 的 viewer 面板

生成的 `.rrd` 文件会保存在：

```bash
.rds-artifacts/
```

## 9.1 播放原始相机视频

质量页的联动时间轴可以直接播放当前 episode 的原始相机视频。前端先请求项目作用域的
`video-url` 端点，后端用项目门禁确认项目与 episode 后，签发绑定 `project_id`、`episode_index`
和精确 camera key 的短时效签名 URL（默认 300 秒）。浏览器媒体元素凭该链接按字节范围读取，
不再依赖宿主 cookie 或 `auth_request`；链接过期、被篡改或换用其他项目/episode 上下文都会被拒绝。

路径解析有两条边界：camera key 必须精确出现在该 episode 的 `video_files` 中，路径解析后必须同时
位于数据集根目录和 `RDS_FS_ROOTS` 白名单内。未知 camera、空 `video_files`、缺失文件、路径穿越或
指向白名单外的符号链接都会明确失败，不会回退到任意其他视频。

原始视频文件可能由多个 episode 通过时间偏移共用。端点只返回该 episode 声明的相机文件字节，
不提供逐 episode 的字节级隔离；界面会同时说明这一边界。视频缺失、编解码器无法直接播放、签名过期
或访问被拒绝时，时间轴、状态曲线、证据帧和标注轨道仍可继续使用。

联动时间轴用 episode 相对秒作为唯一时间坐标：视频播放位置、状态曲线游标和阶段/子目标/错误/
恢复/指令核验/审计事件轨道共享同一个游标。点击轨道条目会移动到起始时间、在相机确定时定位视频、
在可用曲线上高亮区间，并同步选中同一条证据；拖动时间标尺会按动画帧节流更新所有关联视图，
不会重新请求标注时间线或事件数据。v1 条目没有相机字段时，只有该 episode 恰好声明一个相机才会
确定性地使用它；多相机且条目未给出相机时显示 `camera-unavailable`，不猜测相机。

这些操作都是只读的：不会修改清理结果、审核留痕、标注时间线、归档状态或审计事件。20 分钟
episode 的构造样本只用于功能验证（连续拖动与事件点击），不用于准确率结论。F3/F4 黄金集指标在
没有人工标注黄金集前仍为 `unavailable` / `unverified`，界面和验收说明都不会声称 `Spearman >= 0.7`。

## 10. 导出 ACT 风格 HDF5

选择 episode 后，点击 HDF5 导出按钮。

第一版导出的 HDF5 结构是：

```text
/action
/observations/qpos
/observations/timestamp
```

同时写入这些属性：

```text
asset_source        # real / synthetic / mixed / unclassified（无 provenance 时）
provenance_ref
provenance_sha256
source_format
episode_index
sim                 # 仅 real 写 false、synthetic 写 true；mixed/unclassified 不写
```

无 provenance 的旧数据保持 `unclassified`，不会伪造 `sim`。要求布尔 `sim` 的消费者遇到 mixed/unclassified 会收到明确错误。

导出文件也会保存在：

```bash
.rds-artifacts/
```

文件名类似：

```text
e252f69849d4-episode-000000.hdf5
```

## 10.1 数据来源与隔离门禁（v1）

上传数据集/文件夹 API 现在要求声明 `origin`（`real`、`synthetic` 或 `mixed`），并可附带：

- `provenance_json`：v1 provenance 文档 JSON 字符串；synthetic/mixed 和非 recorded 信号必填。
- `signals_json`：真实数据可直接声明 `{"action":"recorded","observation.state":"recorded"}`，服务会生成并保存 provenance 工件。

`unclassified` 只是旧数据的读取表示，不能作为新写入的来源。资产来源与信号血缘是两个独立维度：`source`/`origin` 描述资产，`signals[].derivation` 描述 `recorded`、`estimated`、`distilled` 或 `absent`；真实资产不会自动推断信号为 recorded。`distilled` 信号必须提供 producer 名称/版本、教师数据集引用、校准证据和人工复核状态，否则摄取会被拒绝并给出字段名。

真实训练/导出默认拒绝 synthetic、mixed、unclassified，以及选用的 estimated/distilled、未知或 absent 的必需信号。训练门禁从生效配置与 loader 解析实际 episode 清单并绑定 manifest；`project_ids` 只是血缘记录，不能作为训练输入的证明。人工审核可以记录决定、人员、时间和原因，但不会把派生信号变成实测 `passed`。

非 real-only 导出需要在 `ExportOptions` 里显式设置 `confirm_non_real_export=true` 并提供 `actor_id`。审计记录包含 actor、时间、目标、四类来源计数与比例，以及绑定 episode ID、来源、provenance 哈希和目标的 `selection_digest`；选择或 provenance 变化后需要重新确认。即使确认过，也不能把该选择提交为真实训练集。

旧质检结果仍然可读。无法补齐证据、producer 或分类的 finding 会返回结构化 legacy 视图，保留原始 payload 与缺失原因，不会伪装成合法 v1 事件。

规范性契约和示例：

- `openspec/changes/define-audit-provenance-contracts/specs/quality-audit-events/spec.md`
- `openspec/changes/define-audit-provenance-contracts/specs/dataset-provenance-governance/spec.md`
- `contracts/audit-provenance/v1/`（JSON Schema、fixtures 和字段映射）

同目录的 `contract-v1.md` 是非规范工作稿，不覆盖上述 capability spec。

```bash
python3 contracts/audit-provenance/v1/validate_fixtures.py
PYTHONPYCACHEPREFIX=/tmp/rds_pycache python3 -m unittest discover -s robot-data-studio/tests/contracts -v
node --experimental-strip-types --test backend/tests/provenance/validate-fixtures.ts
```

## 10.2 审核全链路留痕

每次核验（`verify`）、批准（`approve`）、驳回（`reject`）以及旧接口直接状态裁决（`status`）都会保留审核留痕，记录 actor（未认证时为既有匿名表示）、时间、动作或状态、备注、有效结果，以及门禁改变请求状态时的拒绝原因。原有两个审核槽位、跃迁规则、`archive_passed` 和真实数据门禁语义保持不变。

在审核面板中，可以从当前 episode 的归一化审计事件选择依据事件，来源合并了：

- 筛选摘要（filter summary）中的归一化 finding；
- 清洗结果 findings 中的归一化事件。

可引用事件包括当前 episode 的事件以及匹配当前数据集的 dataset 级 v1 事件。旧版视图（legacy view）会显示但不可引用。通过 `GET /api/projects/{project_id}/episodes/{episode_index}/normalized-events` 可读取当前 episode 的合并事件列表。勾选依据只改变本地选择，不会提交裁决；切换 episode 或项目会清空选择，裁决成功后也会清空。若事件列表加载失败，面板会提示依据不可用，但仍允许在不引用依据的情况下核验、批准或驳回。

提交 `basis_event_ids` 时，服务端会在修改任何状态前校验：ID 不能为空或重复，必须解析到当前 episode 可见的 v1 `AuditEvent`（包括 dataset 级事件），旧版视图、未知事件或属于其他 episode/数据集的引用会返回 400，且不会改变审核状态、备注或摘要。不提供引用仍合法，会明确记录空的依据列表，而不会伪造证据。

版本快照全部由服务端根据权威记录生成，忽略调用方提交的版本字段：

- 被引用 v1 事件的 `producer`（kind/name/version 以及适用时的 model/model_version/prompt_version）；
- 当前 episode 的 v1 标签时间线 producer 声明（若时间线不存在或无法读取则不记录，不阻塞审核）；
- 已存储清洗摘要 `CleaningSummary.config.vlm` 中已启用的 VLM 评分配置：provider、model、model_version 与由已存 prompt 的 UTF-8 内容计算得到的 `sha256:<hex>` Prompt 版本。不会读取实时项目 `vlm-settings`，也不会在审核时调用 VLM。VLM 未启用时显示“不适用”，缺失字段显示“未记录”或“不适用”，不猜测默认值。

旧审核记录和旧主站数据行保持可读，新字段显示为“未记录”，读取时不会重写原数据。筛选、时间线或清洗重新生成不会改写已记录的依据与版本快照；清洗重跑在 `overwrite_manual=false` 时保留审核留痕，显式 `overwrite_manual=true` 仍按既有规则覆盖人工结果及留痕。

主站 RDS 通过 `rds_cleaning_result.reviewTrace` 可空 JSON 列持久化规范化审核留痕（`verification`/`approval`/`manual` 槽位），`reviewNote` 继续独立保存审核备注。实体将该列声明为 `simple-json` 且允许为 `null`，迁移 `1770000000001-add-review-trace-to-rds-cleaning-result` 在数据库中新增原生 `json` 列，与既有 `perAttributeScores`、`findings` 列的声明方式一致；回滚只删除 `reviewTrace` 列，不影响 `reviewNote`。旧数据行的 `reviewTrace` 为 `null`，读取为未记录且不重写原数据。

每次被接受的裁决都会通过既有结构化结果回写链路同步到主站。裁决响应新增顶层 `review_sync`：

- `synced`：已写入主站 RDS；
- `skipped`：项目未在主站注册或缺少主站 `project_uuid`，不发起上传；
- `failed`：主站回写失败并附带错误信息。此时本地审核状态与留痕仍保留，不回滚；后续裁决或清洗回写会携带最新完整摘要重试同步。

工作台在同步失败时显示警告和错误原因，同时继续展示本地已保存的审核状态与留痕。

## 10.3 成本核算与预算保护

每个项目可配置模型调用单价（按每百万 input/output token 计价）和可选的单次批处理预算，通过 `GET/PATCH /api/projects/{project_id}/cost-settings` 读取和更新。当前工作台仅在成本核算区域只读展示价格、费用与预算状态，没有提供单价/预算的可视化编辑入口；配置必须通过上述项目 API 完成。配置不含任何 API 密钥。

每次调用模型都会在该 episode 上记录一条不可变成本记录：episode 序号、实际送入模型的图像数（主视角采样帧加每个补充相机各一帧，而非相机总数或全片帧数）、episode 时长、input/output token 数、当时的单价、计算出的费用，以及来源标记。模型响应带 token `usage` 时记为 `measured`；不带时按已存请求输入做确定性估算并明确记为 `estimated`，绝不冒充实测。质检评分链与标注时间线链都接入同一套成本构建；重新生成筛选、时间线或清洗结果不会改写已记录的成本，旧记录读取为“未记录”。

逐集成本汇总到清洗摘要（`total_cost`、`cost_count`），并可通过 `GET /api/projects/{project_id}/cost-table?format=json|csv` 生成按项目的成本表，经既有签名产物下载链接获取；导出复用产物目录白名单约束。主站 RDS 以 `rds_cleaning_result.cost`（可空 JSON）和 `rds_dataset.totalCost`（可空浮点）持久化，随结构化结果回写保存，旧行读取为 null，且不影响 `reviewNote`/审核留痕。迁移只新增这两列，回滚只删除它们。

批处理（清洗、筛选、流水线）在调用任何模型前，先用已存 episode 元数据、配置单价与计划模型输入计算估算费用。估算超出预算时，运行在任何模型调用和状态变更前暂停：非流式请求返回 409 并附估算值与预算，流式流水线发出终态 `budget_paused` 事件并结束流（不会让前端无限等待）。工作台显示估算、暂停原因和显式“继续并接受费用”操作；继续时需记录操作者与接受的估算值，且只放行一次该运行。采样估算误差在构造样本上按低于 20% 验收；这属于功能验收，不等于对所有模型的通用保证。当前无黄金集，费用精度不以人工标注黄金集指标替代。

## 10.4 执行评分、统一总分与黄金集目标

三因子执行评分：`cleanliness`（视觉质量、极值、元数据完整性、运动学一致性与姿态对齐的可用阶段分按 `quality_weights` 聚合）、`steadiness`（突变、时间同步与多模态对齐）、`efficiency`（轨迹路径效率与相对数据集中位时长的运行时效率）。每个因子返回 `[0,1]` 数值或带 `limitation` 的 `null`；证据缺失时不编造默认值。因子权重通过 `execution_weights` 配置并随清洗请求提交，必须恰好包含三个键、有限且位于 `[0.25, 3.0]`，非法配置在运行筛选或调用模型前被拒绝。

统一总分保留 `data_quality_score`（确定性评分）、`task_success_score`（可用时的 VLM 评分）与 `score`（统一总分）。有效 VLM 评分可用时 `score = 0.7 * data_quality_score + 0.3 * task_success_score`；VLM 禁用、不可用、报错或无有效评分时 `score = data_quality_score`，不插入虚构 VLM 分数。关键完整性错误保持 `excluded`；VLM 失败不能产生 `passed`；VLM 输出不能把确定性未通过的结果提升为 `passed`；无确定性评分时为 `unscored`。评分器版本为 `quality-rules-v3`，旧版结果保持可读且 `execution_factors` 为未记录，`cleaning_summary` 在版本不一致时返回 `requires_rerun=true` 与 `previous_scorer_version`，不静默重写。主站 RDS 仍使用既有 `score`、`perAttributeScores`、`scorerVersion` 字段，不新增迁移。

黄金集评估模块 `quality.golden_set.evaluate_golden_set` 只在提供显式人工排序黄金集且至少有两个可比 episode 时计算统一评分与人工排序的 Spearman 相关，并以 `>= 0.7` 作为通过目标；无黄金集时返回 `available=false`、`value=null`、`status=unavailable`、`verification=unverified` 及缺失黄金集原因。构造夹具测试以 `fixture_only=true` 标注为契约/计算验证，不宣称生产准确率。当前无人工黄金集，验收报告 `docs/EXECUTION_SCORING_ACCEPTANCE.md` 记录该目标尚未验证。完整契约见 `docs/EXECUTION_SCORING.md`。

## 11. 验证整个流程

如果你想确认本地状态是健康的，执行：

```bash
.venv/bin/pytest -q
.venv/bin/ruff check apps packages tests scripts
pnpm test:web
pnpm build:web
```

如果没有全局 pnpm，把最后两行换成：

```bash
/Users/peterxie/.cache/codex-runtimes/codex-primary-runtime/dependencies/bin/pnpm test:web
/Users/peterxie/.cache/codex-runtimes/codex-primary-runtime/dependencies/bin/pnpm build:web
```

当前这套 MVP 已经验证过：

- 后端测试通过
- 前端测试通过
- 前端 production build 通过
- LeRobot 样例数据可导入
- 清洗 Pipeline 可生成通过、待审查、排除三类状态
- 待审查 episode 可人工通过或排除
- episode 0 可生成 Rerun `.rrd`
- Rerun WebViewer 可正常加载
- episode 0 可导出 HDF5

## 11. 常见问题

### 11.1 页面打不开

先确认前端服务是否启动：

```text
http://127.0.0.1:5173
```

如果打不开，重新执行：

```bash
pnpm dev:web
```

### 11.2 导入失败

检查后端是否启动：

```text
http://127.0.0.1:8000
```

再检查数据集目录是否存在：

```bash
ls data/samples/lerobot-pusht
```

正常应该能看到 `meta`、`data`、`videos` 这些目录。

### 11.3 Rerun 一直加载不出来

先确认已经运行过：

```bash
pnpm install
```

前端启动或构建时会自动复制 Rerun WebViewer 需要的 WASM 文件到：

```bash
apps/web/public/rerun/re_viewer_bg.wasm
```

如果缺失，可以重新启动前端：

```bash
pnpm dev:web
```

### 11.4 HDF5 导出后去哪里找

导出文件默认在：

```bash
.rds-artifacts/
```

可以用下面命令查看：

```bash
ls -lh .rds-artifacts/*.hdf5
```

## 12. 后续扩展方向

这个 MVP 的接口已经按 reader / viewer / exporter 分层，后面可以继续加：

- 数据质量检查：缺帧、NaN、时间戳不连续、episode 长度异常
- 清洗规则：过滤坏 episode、裁剪片段、重采样、字段修复
- 格式转换：LeRobot、HDF5、ROS bag、Zarr、RLDS 等
- 坐标系转换：相机坐标、机器人 base/world 坐标、end-effector pose 转换
- 评分系统：规则评分 + VLM 辅助检查
- 数据集报告：每个数据集自动生成质量 summary 和可导出的 report

第一版的目标不是把所有功能堆满，而是先把“导入 → 可视化回放 → 导出”这条最核心的闭环跑稳。

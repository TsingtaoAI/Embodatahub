# 数据集适配器契约与接入指南

本文档说明 RDS 的版本化数据集适配器契约、两个示范适配器、失败关闭（fail-closed）边界，以及新增数据集适配器的接入与验收步骤。示范适配器只验证契约和流程，不代表对 RoboDojo 或 DROID 生产数据所有历史变体的完整兼容；真实数据集若存在不同布局，应按版本化方式扩展声明和校验。

## 版本化适配器契约

每个适配器通过类上的 `adapter_contract`、或直接 `contract` 属性声明契约。契约版本常量 `ADAPTER_CONTRACT_VERSION = "1.0"`；声明必须完整包含以下五部分，缺任一项或嵌套字段都会在注册时被 `IncompleteAdapterContract` 拒绝并列出缺失项：

- **格式身份** `format_identity`：`format_id`（小写字母/数字/下划线，字母开头）、`format_version`（非空无空白版本串）、`contract_version`（当前仅支持 `1.0`）。
- **能力** `capabilities`：必须显式声明 `can_import`、`can_export`、`supports_frames`、`supports_video`、`supports_subtasks` 五个布尔值。
- **输入校验规则** `validation_rules`：非空规则列表，每项包含 `rule_id`、`description`，可选 `severity`（`error`/`warning`，默认 `error`）；`rule_id` 不得重复。
- **规范元数据声明** `normalized_metadata.field_sources`：必须覆盖 `path`、`format`、`version`、`robot_type`、`total_episodes`、`total_frames`、`fps`、`video_keys`、`scalar_keys`、`features` 全部字段并给出非空来源说明。
- **sidecar 要求** `sidecar_requirements`：列表（可以为空，但必须显式声明）；每项包含 `name`、`path`、`required`、`description`，可选 `schema_version`。路径必须是数据集根目录内的相对 POSIX 路径，禁止 `..` 和绝对路径。

注册由 `FormatRegistry` 负责，无需修改核心解析流程：

```python
from robot_data_studio.formats import FormatRegistry

registry = FormatRegistry(adapters=[MyDatasetAdapter])
contract = registry.adapter_contract("my_dataset")
capabilities = registry.capabilities("my_dataset")
adapter = registry.open_dataset("/path/to/dataset", format_hint="my_dataset@1.0")
```

`FormatRegistry.default()` 可以直接打开已内置的示范适配器；新增适配器可通过构造参数 `adapters=[...]` 或实例方法 `registry.register_adapter(MyDatasetAdapter)` 注册。能力查询结果还会出现在 `GET /api/formats` 的可选字段 `format_version`、`contract_version`、`capabilities`、`validation_rules` 和 `sidecar_requirements` 中。

冲突和非法声明均为明确错误：

- 相同 `format_id` 与 `format_version` 重复注册时抛出 `ConflictingAdapterRegistration`，错误列出冲突项（如 `capabilities.can_export`、`validation_rules`、`normalized_metadata`、`sidecar_requirements`、`identity.contract_version`）。
- 与内置格式 `format_id` 冲突同样拒绝注册。
- 值或类型不合法（例如不支持的 `contract_version`、非法 `format_id`、重复规则、越界 sidecar 路径）抛出 `InvalidAdapterContract`。

## 规范元数据与 episode 输出

适配器实现 `probe`、`validate_input`、`metadata`、`list_episodes`、`episode`、`read_episode_frames`，并返回现有 `DatasetMetadata`、`EpisodeSummary`、`EpisodeFrame`：

- `metadata().format` 必须等于契约 `format_id`，`metadata().version` 必须等于 `format_version`。
- `metadata().total_episodes` 等于 episode 数量，`total_frames` 等于各 episode 帧数之和。
- 当 `supports_video` 为 `false` 时，`video_keys` 和各 episode 的 `video_files` 必须为空；当 `supports_subtasks` 为 `false` 时，episode 的 `subtasks` 必须为空。
- `supports_frames` 为 `true` 时，读取帧的数量、`frame_index` 递增顺序、时间戳非负且非递减、状态/动作向量为有限数值。

## 示范适配器与样例 fixture

两个示范适配器均带有可运行 fixture 和共享契约测试，输出规范元数据与 episode 列表，可直接进入现有项目流程。

### RoboDojo 风格示范适配器

- 格式身份：`robodojo_demo@1.0`
- fixture：`tests/formats/fixtures/robodojo_demo/`
- 布局：
  - 必填 sidecar `robodojo.manifest.json`：`format`、`format_version`、`manifest_version: 1`、`robot_type`、`fps`、`features`（至少包含 `observation.state` 与 `action`）、`scalar_keys`、`episodes`（`episode_index`、`task`、`file`）。
  - episode 文件：`tasks/<task>/episode_XXXXXXXX.json`，包含 `episode_index`、`instruction`、非空 `frames`（`timestamp`、`observation_state`、`action`）以及可选 `subtasks`（`start_frame`、`end_frame`、`prompt`、`skill`、`track`、`is_mistake`）。
- 能力：可导入、不可导出、支持帧与子任务、不支持视频。

### DROID 风格示范适配器

- 格式身份：`droid_demo@1.0`
- fixture：`tests/formats/fixtures/droid_demo/`
- 布局：
  - 必填 sidecar `droid.manifest.json`：`format`、`format_version`、`manifest_version: 1`、`robot_type`、`fps`、`features`、`scalar_keys`、`recordings`（`episode_index`、`recording_id`、`instruction`、`path`）。
  - 轨迹文件：`recordings/<recording_id>/trajectory.json`，包含匹配的 `recording_id`、等长非空的 `timestamps_seconds`、`observation_state` 与 `actions` 数组。
- 能力：可导入、不可导出、支持帧、不支持视频与子任务。

### RoboDojo 真机 HDF5 适配器

- 格式身份：`robodojo_hdf5@v1.0`，与 HDF5 内的 `data_format_version = v1.0` 对齐。
- fixture：`tests/formats/fixtures/robodojo_hdf5/`（两集小型确定性 HDF5，可用 `tests/formats/robodojo_hdf5_fixture.py` 重建）。
- 布局：
  - 根目录可包含一个或多个 episode HDF5（`.hdf5`/`.h5`，按自然序编号）；也支持直接传单个 HDF5 文件，此时其父目录作为相对路径根。
  - 每个文件必须包含标量数据集 `data_format_version`（仅 `v1.0`）、`instruction`、`additional_info/frequency`。
  - `state` 与 `action` 组各自必须恰好包含六个双机械臂字段：`left_arm_joint_states`（6）、`left_ee_joint_states`（1）、`left_ee_poses`（7）、`right_arm_joint_states`（6）、`right_ee_joint_states`（1）、`right_ee_poses`（7）；帧数一致且宽度固定。规范状态/动作向量按该固定顺序拼接为 28 维，并在 `features` 中声明字段名与来源路径。
  - `vision/<camera>` 组必须只包含 `colors`（每帧 JPEG 字节串，长度等于帧数）与 `shape`（`[height, width, 3]`）；相机键规范化为 `observation.images.<camera>`。
- 能力：可导入、不可导出、支持帧与视频、不支持子任务。无必填 sidecar。
- 视频缓存：首次访问 episode/读取帧时，按需把 `vision/<camera>/colors` 的 JPEG 序列以原子方式编码为 `<root>/.robodojo_hdf5_cache/<hash>/<camera>.mp4`，供现有视觉质检、多模态对齐、montage 与媒体 URL 路由使用；不修改原始 HDF5 文件。缓存键包含源文件大小与修改时间，源文件变化会生成新缓存。
- 失败关闭：`data_format_version` 不是 `v1.0` 抛 `UnsupportedAdapterVersionError`；缺少/多余顶层字段或 state/action 字段、宽度或帧数不一致、相机布局或频率跨集不一致、非有限状态/动作、损坏 JPEG 均抛 `CorruptDatasetError` 并指出文件与字段；显式 hint 指向非 HDF5 输入也会失败而不是回退到其他适配器。

运行新增适配器测试及示范适配器测试：

```bash
cd robot-data-studio
pytest -q tests/formats/test_adapter_contract.py \
  tests/formats/test_robodojo_adapter.py \
  tests/formats/test_robodojo_hdf5_adapter.py \
  tests/formats/test_droid_adapter.py \
  tests/formats/test_adapter_fail_closed.py \
  tests/formats/test_new_adapter_onboarding.py
```

如果使用仓库虚拟环境，将 `pytest` 替换为 `../.venv/bin/python -m pytest`。

## 失败关闭边界

适配器框架对未知、损坏和不完整输入显式失败，不回退到其他适配器，也不猜测目录结构：

- **未知格式**：`open_dataset` 抛出 `UnsupportedDatasetFormat`，并列出已检查的候选格式（含版本化示范格式和既有内置格式）；`format_hint` 为未知值时同样报错并列出候选。
- **格式版本不兼容**：声明的 `format_version` 与适配器契约不一致时抛出 `UnsupportedAdapterVersionError`，指出找到与期望的版本。
- **sidecar 缺失**：必填 sidecar 缺失时抛出 `MissingSidecarError`，消息包含缺失的 sidecar 名称和相对路径；未提供 hint 且缺少声明 sidecar 的目录不会被自动识别成其他格式。
- **输入损坏或字段缺失**：manifest 或 episode/轨迹文件 JSON 不可解析、缺少必需字段、数值非有限、维度不一致、时间戳倒退或子任务越界时抛出 `CorruptDatasetError`，指出出错文件路径和字段名。
- **多适配器同时匹配**：自动探测发现多个适配器都匹配时抛出 `UnsupportedDatasetFormat` 并报告歧义，要求显式 `format_hint`，不会静默选择第一个。
- **显式 hint 不替换**：显式指定格式时只交给目标适配器校验或报错，不会转交给其他适配器。

## 新增数据集接入步骤

1. **确定格式身份与布局**：分配唯一 `format_id` 与 `format_version`；把固定布局和 sidecar 文件名写入契约，不要依赖目录猜测。
2. **声明完整契约**：在适配器类上使用 `contract` 或 `adapter_contract()` 提供格式身份、能力、输入校验规则、规范元数据来源和 sidecar 要求。
3. **实现校验与读取**：在构造函数/`validate_input` 中先校验必填 sidecar，再校验 manifest 身份、版本与所有字段；对 JSON 读取和文件引用使用 `validate_required_sidecars`、`read_json_document`、`resolve_relative_file`。所有缺失、损坏和版本不兼容均抛出契约异常。
4. **实现只读接口**：按照 `DatasetMetadata` 声明填充规范元数据，实现 `list_episodes`、`episode`、`read_episode_frames`，确保返回副本且不修改源数据。
5. **无需修改核心代码**：在应用或独立模块创建适配器类，通过 `FormatRegistry(adapters=[MyAdapter])` 或 `registry.register_adapter(MyAdapter)` 注册。
6. **添加 fixture**：把小型、确定性、无外部网络依赖的样例数据提交到 `tests/formats/fixtures/<format_id>/`；fixture 必须包含所有必填 sidecar 和至少一个包含帧数据的 episode。不要在 fixture 中放入凭证或机器相关路径。
7. **接入共享契约测试**：新增 `tests/formats/test_<format_id>_adapter.py`，调用 `run_adapter_contract_suite(MyAdapter, fixture_root, tmp_path=tmp_path, expected_episode_count=...)`，并补充格式特有的断言（版本、episodes、规范元数据、子任务等）。
8. **验证错误路径**：共享套件会自动验证必填 sidecar 缺失和损坏 sidecar 的失败关闭行为；适配器还应覆盖版本不兼容、字段缺失、损坏 episode 文件和多格式歧义等场景。
9. **运行验收命令**：运行上面的共享测试命令，并确认新测试通过；若改动涉及 API 格式列表，运行 `tests/formats/test_adapter_contract.py` 中的能力查询断言。

可参考 `tests/formats/test_new_adapter_onboarding.py` 中的最小示例适配器：它只使用公开契约和注册接口新增 fixture，没有修改核心解析或质量流程，并通过共享契约测试。

## 验收清单（≤ 1 人日）

以下清单按单人熟悉代码库的情况估算，合计不超过 8 小时（1 人日）：

- [ ] 无核心代码改动即可注册适配器（预估 1.5h）：`FormatRegistry(adapters=[...])` 或 `register_adapter` 成功，`adapter_contract`/`capabilities` 可查询。
- [ ] 完整契约声明通过校验（预估 1.5h）：五项声明齐全，无缺失项；相同身份冲突注册被 `ConflictingAdapterRegistration` 拒绝并指出冲突项。
- [ ] 输入校验与失败关闭（预估 2h）：未知格式、版本不兼容、必填 sidecar 缺失、JSON/字段损坏、多匹配歧义均返回明确错误且不回退。
- [ ] 样例 fixture 符合要求（预估 1h）：位于 `tests/formats/fixtures/<format_id>/`，包含必填 sidecar、可读 episodes 与确定性帧数据。
- [ ] 共享契约测试通过（预估 1.5h）：`run_adapter_contract_suite` 与新增格式测试全部通过，测试命令已记录在文档。
- [ ] 文档更新（预估 0.5h）：记录格式布局、sidecar 字段、能力声明和验收命令。

验收标准：新增测试通过、两个示范适配器测试保持通过，且不修改核心解析/质量流程；所有失败场景均为显式异常，不出现启发式目录猜测或静默适配器替换。

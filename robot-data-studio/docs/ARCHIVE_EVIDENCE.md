# 归档证据包与产物完整率

本说明对应 RDS 的 episode 归档边界：每次成功归档一集，RDS 会在自己的 artifact store 中保存并绑定一个内容寻址的证据包，包内包含审计报告快照、当前标注包和 provenance 文档。主站仍接收既有 HDF5 文件与 provenance 元数据，主站 API 不变；RDS 归档记录把主站返回的 `file_uuid` 与该证据包绑定。RDS 是证据包的所有者。

## 证据包组成与清单

每次成功归档生成一个清单（manifest）和三个成员：

| 角色 | 内容 | 存储位置 |
| --- | --- | --- |
| `audit_report` | 审计报告 v1 快照 | `projects/<project_id>/archive-evidence/audit-report-<sha256>.json` |
| `label_package` | 该 episode 当前发布的 `LabelTimeline v1` 包引用 | 既有 `artifacts/label-timeline/label-<label_version>.json` |
| `provenance` | 已校验的 provenance 文档规范化字节 | `projects/<project_id>/archive-evidence/provenance-<sha256>.json` |
| manifest | 上述三类成员的绑定清单 | `projects/<project_id>/archive-evidence/bundle-<sha256>.json` |

清单字段固定为：`schema_version: "1.0"`、`bundle_type: "archive_evidence_bundle"`、`project_id`、`episode_index`、`episode_id`、`mission_uuid`、`archived_at`、`quality_version`、`label_version`、`provenance_sha256`、`members`。`members` 恰好包含 `audit_report`、`label_package`、`provenance`，每项记录内容寻址 `ref` 与 `sha256`；`label_package` 额外记录 `label_version`。清单规范化字节的 SHA-256 即 `bundle_sha256`。清单、审计报告和 provenance 成员都按排序键紧凑 UTF-8 JSON 写入；已存在的内容寻址引用若字节不同则 fail closed，不覆盖已有产物。

### 审计报告 v1

审计报告由持久化质检结果和既有 audit adapter 输出确定性生成，字段为：`schema_version: "1.0"`、`report_type: "archive_audit_report"`、`project_id`、`episode_index`、`episode_id`、`quality_version`、`quality_updated_at`、`quality_status`、`quality_source`、`quality_result`、`audit_events`。`quality_result` 快照持久化质检事实；`audit_events` 保留既有事件文档以及显式的旧版视图（legacy view），不虚构事件或缺失字段。报告不写入归档墙钟时间，归档时间只记录在清单中；相同输入重复生成得到的字节和 SHA-256 完全一致。校验会检查必填字段、schema 版本/类型、项目与 episode 身份以及成员哈希。

### 当前标注包选择

归档只选择该 episode 当前发布的标注包引用（`LabelTimeline v1` 的 current package），通过既有 content-addressed package store 解析并用既有校验器与证据解析器校验。当前包缺失时报告 `label_package` 缺失并拒绝归档，不回退到历史包或 replay 包；即使历史包仍存在也不会被选中。

### provenance 门禁与旧数据

provenance 成员使用该 episode 已保存的 provenance 文档并通过当前 provenance 门禁重新校验，成员按规范化字节内容寻址。旧 episode 若只有读取视图 `unclassified`、没有已验证的 provenance 文档，则归档 fail closed 并报告 provenance 缺失/不合法；不会合成 provenance、不回退到旧值，也不推断真实来源。需通过既有显式来源声明/导入路径补齐 provenance 后重试。

## 归档结果与状态接口

归档接口保持既有字段不变并增加证据包字段：

```json
POST /api/projects/proj-1/archive
{
  "episode_indexes": [0],
  "mission_uuid": "mission-1",
  "project_uuid": null,
  "force": false
}
```

成功响应示例：

```json
{
  "mission_uuid": "mission-1",
  "results": [
    {
      "episode_index": 0,
      "status": "archived",
      "filename": "dataset_ep000000.hdf5",
      "file_uuid": "b7f6c1f0-6d5b-4f31-a2f8-1e9c2d3b4a5c",
      "error": null,
      "bundle_ref": "projects/proj-1/archive-evidence/bundle-<sha256>.json",
      "bundle_sha256": "<sha256>",
      "bundle_status": "complete",
      "bundle_error": null,
      "missing_members": [],
      "label_version": "<label_version>",
      "label_package_ref": "artifacts/label-timeline/label-<label_version>.json"
    }
  ]
}
```

失败结果按 episode 返回 `status: "failed"`、`bundle_status: "incomplete"`、`bundle_ref: null`、`bundle_sha256: null`、`bundle_error` 以及 `missing_members`（例如 `["label_package"]` 或 `["provenance"]`）；失败不会写入或链接不完整证据包。批次中的一集失败不影响其他集的归档结果。

归档状态：

```json
GET /api/projects/proj-1/archive
```

```json
{
  "mission_uuid": "mission-1",
  "dataset_name": "dataset",
  "items": [
    {
      "episode_index": 0,
      "status": "archived",
      "filename": "dataset_ep000000.hdf5",
      "mission_uuid": "mission-1",
      "file_uuid": "b7f6c1f0-6d5b-4f31-a2f8-1e9c2d3b4a5c",
      "md5": "<md5-base64>",
      "source_updated_at": "2026-12-17T00:00:00Z",
      "archived_at": "2026-12-17T00:01:00+00:00",
      "error": null,
      "provenanceSha256": "<sha256>",
      "qualityVersion": "quality-rules-v3",
      "bundle_ref": "projects/proj-1/archive-evidence/bundle-<sha256>.json",
      "bundle_sha256": "<sha256>",
      "bundle_status": "complete",
      "bundle_error": null,
      "missing_members": [],
      "label_version": "<label_version>",
      "label_package_ref": "artifacts/label-timeline/label-<label_version>.json"
    }
  ],
  "summary": {
    "passed": 1,
    "archived": 1,
    "failed": 0,
    "archived_episodes": 1,
    "complete_bundles": 1,
    "legacy_unverified": 0,
    "artifact_completeness": 1.0
  }
}
```

旧归档记录没有证据包字段时保持可读，读取时映射为 `bundle_status: "legacy_unverified"`、`bundle_ref: null`、`bundle_sha256: null`，不会被伪造成完整证据包，也不会被计为完整归档。

### 产物完整率公式

- `archived_episodes`：`status == "archived"` 的条目数（包含旧归档条目）。
- `complete_bundles`：`status == "archived"` 且 `bundle_status == "complete"` 的条目数。
- `legacy_unverified`：`bundle_status == "legacy_unverified"` 的条目数。
- `failed` 条目不计入分母。
- `artifact_completeness = complete_bundles / archived_episodes`（当 `archived_episodes > 0`），否则为 `null`。

只有 `archived_episodes > 0` 且 `complete_bundles == archived_episodes` 时才表示 100%。项目没有任何已归档条目时返回 `null`，UI 显示为不适用；旧归档条目留在分母、不计入分子，所以存在旧归档条目时完整率低于 100%。

## 幂等、重归档与失败保留

归档幂等比较在既有 mission、状态、质检结果更新时间、provenance 哈希和质检规则版本之外纳入 `bundle_sha256`，并保持“空值永不等于非空值”的旧规则。未变化的完整归档返回 `status: "skipped"`，不重复上传或创建证据包。旧条目证据包字段为空时，一旦存在有效新证据包即可重新归档。

标签包、provenance、审计报告输入或质量版本变化后，再次归档会产生新的证据包并替换当前归档条目的绑定；成功重归档替换当前条目与 `file_uuid`，旧证据包产物保持不可变且不被改写。失败的首次归档会记录一条 `failed` / `bundle_status: "incomplete"` 条目并保留 `bundle_error` 与 `missing_members`；补齐缺失成员后重试可成功替换该失败条目，不产生重复上传或重复目标记录。若该 episode 已有成功的已归档条目，失败的重归档尝试只在操作结果中报告失败，不覆盖已有归档条目及其证据包绑定。

## 只读证据校验接口

```json
GET /api/projects/{project_id}/archive/evidence/{episode_index}
```

接口解析该 episode 的当前归档绑定，重新校验清单摘要、成员内容哈希以及当前标注包和 provenance 合同，返回清单、成员引用/哈希与逐成员校验结果。完整证据包响应示例：

```json
{
  "episode_index": 0,
  "bundle_status": "complete",
  "bundle_ref": "projects/proj-1/archive-evidence/bundle-<sha256>.json",
  "bundle_sha256": "<sha256>",
  "manifest": {
    "schema_version": "1.0",
    "bundle_type": "archive_evidence_bundle",
    "project_id": "proj-1",
    "episode_index": 0,
    "episode_id": "proj-1/ep-0",
    "mission_uuid": "mission-1",
    "archived_at": "2026-12-17T00:01:00+00:00",
    "quality_version": "quality-rules-v3",
    "label_version": "<label_version>",
    "provenance_sha256": "<sha256>",
    "members": {
      "audit_report": {
        "ref": "projects/proj-1/archive-evidence/audit-report-<sha256>.json",
        "sha256": "<sha256>"
      },
      "label_package": {
        "ref": "artifacts/label-timeline/label-<label_version>.json",
        "sha256": "<label_package_sha256>",
        "label_version": "<label_version>"
      },
      "provenance": {
        "ref": "projects/proj-1/archive-evidence/provenance-<sha256>.json",
        "sha256": "<sha256>"
      }
    }
  },
  "members": [
    {
      "role": "audit_report",
      "ref": "projects/proj-1/archive-evidence/audit-report-<sha256>.json",
      "sha256": "<sha256>",
      "valid": true,
      "errors": []
    },
    {
      "role": "label_package",
      "ref": "artifacts/label-timeline/label-<label_version>.json",
      "sha256": "<label_package_sha256>",
      "valid": true,
      "errors": []
    },
    {
      "role": "provenance",
      "ref": "projects/proj-1/archive-evidence/provenance-<sha256>.json",
      "sha256": "<sha256>",
      "valid": true,
      "errors": []
    }
  ],
  "verification": {
    "valid": true,
    "errors": []
  }
}
```

- 清单或成员缺失、被篡改或哈希不匹配时，接口返回明确的逐成员/校验失败（`valid: false` 及 `errors`），不会报告成功。
- 标注包或 provenance 内容不满足当前合同时，对应成员 `valid: false` 并给出原因。
- 旧归档条目的响应为 `bundle_status: "legacy_unverified"`、`manifest: null`、`members: []`、`verification.valid: false`，不伪造证据包引用。
- episode 没有归档记录（或 episode 不存在）时返回 404，不创建或伪造证据包状态。
- 接口及归档面板展示均为只读，不修改数据集、清洗结果、审核留痕、标注、审计事件、provenance 或旧证据包产物。

已导入 production MotionCore 信号的 episode 会在 `members.motioncore` 中保存
signal 值、`mode: production`、远程 task/artifact 标识与 lineage；清单记录该成员
的内容寻址引用和 SHA-256，并在归档校验时重新验证成员内容。Mock 信号不会进入
production 证据包。如果该 episode 有 MotionCore 导入记录但只有 mock 产物，归档会
失败并将 `motioncore` 列入 `missing_members`；没有 MotionCore 运行记录的 episode
不会被误判为缺少已请求产物。

## 职责边界

- **RDS**：生成、校验、内容寻址保存并验证证据包；保存归档记录、主站 `file_uuid` 绑定、完整率汇总与旧条目状态；提供只读校验接口与归档面板展示。
- **主站**：继续接收既有 HDF5 文件、md5/confirm 与 provenance 元数据，不要求保存审计报告、标注包或证据包清单，也不需要新增主站 API。

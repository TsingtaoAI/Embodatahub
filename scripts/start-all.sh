#!/usr/bin/env bash
# ============================================================================
# 5090 发布机守卫（2026-11-16 起）：开发模式已停用。
# 5090 只跑发布产物；开发/热重载统一在本地 ~/rslstudio 进行。
# 发布/重启： bash /data/mashideng/rslstudio-deploy/start-prod.sh
# 健康检查： bash /data/mashideng/rslstudio-deploy/healthcheck.sh
# 原开发版脚本已备份为 scripts/start-all.sh.disabled.<时间戳>
# ============================================================================
echo '[BLOCKED] 5090 是发布机，禁止用 start-all.sh 拉起开发模式（quasar dev / nest --watch / vite）。' >&2
echo '[BLOCKED] 请改用发布模式：bash /data/mashideng/rslstudio-deploy/start-prod.sh' >&2
exit 1

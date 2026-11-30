#!/usr/bin/env bash
# 重启 RDS 后端 (FastAPI :8005), 复刻 scripts/start-all.sh 第 8 节的启动方式。
# 用途: start-all.sh 遇到 8005 已监听会直接跳过, 所以改完后端代码必须用这个脚本才能生效。
#
# 注意: 第一版在 `ss | grep -q X && { ...exit 1; }` 这种写法上踩了 set -e 的坑 ——
# 端口正好释放(grep 返回 1)时整条 && 列表返回非零, set -e 会直接静默退出,
# 于是旧进程已杀、新进程未起、服务就停在那儿。现在改成显式 if, 并且必做健康检查。
set -uo pipefail

PROJECT_DIR=/data/mashideng/rslstudio
RDS_DIR="$PROJECT_DIR/robot-data-studio"
LOG_DIR="$PROJECT_DIR/logs"
LOG_FILE="$LOG_DIR/rds-backend.log"
RDS_PYTHON=/data/mashideng/miniconda3/envs/quadruped/bin/python

set -a
# shellcheck disable=SC1091
. "$PROJECT_DIR/.env"
set +a

port_held() {
    ss -ltn 2>/dev/null | grep -q ":8005 "
}

OLD_PID=$(ss -ltnp 2>/dev/null | grep ":8005 " | grep -oP 'pid=\K[0-9]+' | head -1)
if [ -n "$OLD_PID" ]; then
    echo "stopping old api pid=$OLD_PID (cwd $(readlink "/proc/$OLD_PID/cwd" 2>/dev/null || echo '?'))"
    kill "$OLD_PID" 2>/dev/null
    for _ in $(seq 1 20); do
        port_held || break
        sleep 0.5
    done
    if port_held; then
        echo "ERROR: port 8005 still held after 10s; aborting before touching the log" >&2
        exit 1
    fi
    echo "port 8005 freed"
else
    echo "nothing listening on 8005"
fi

# 旧日志留一份, 免得重启把上一次的报错现场冲掉。
if [ -f "$LOG_FILE" ]; then
    cp "$LOG_FILE" "$LOG_DIR/rds-backend.log.prev"
fi

cd "$RDS_DIR" || exit 1
nohup env PYTHONPATH="$RDS_DIR:$RDS_DIR/packages:${PYTHONPATH:-}" \
    RDS_SAMPLES_DIR="$RDS_SAMPLES_DIR" \
    RDS_ARTIFACT_DIR="$RDS_ARTIFACT_DIR" \
    "$RDS_PYTHON" -m uvicorn apps.api.main:app --host 0.0.0.0 --port 8005 \
    >> "$LOG_FILE" 2>&1 &
disown
NEW_PID=$!
echo "started new api pid=$NEW_PID"

for _ in $(seq 1 60); do
    if port_held; then
        break
    fi
    sleep 0.5
done

if ! port_held; then
    echo "ERROR: new process never bound 8005; last 40 log lines:" >&2
    tail -40 "$LOG_FILE" >&2
    exit 1
fi

sleep 1
echo "--- new api pid ---"
ss -ltnp 2>/dev/null | grep ":8005 "
echo "--- health check ---"
for ep in /api/health /api/formats; do
    printf '  %-20s %s\n' "$ep" "$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:8005$ep")"
done
# 带身份的端点直连本地一定是 401 —— 没有 cookie 是「没登录」, 不是故障。
# 浏览器侧由 nginx 的 auth_request 兜住, 真正要盯的是它别变成 5xx。
printf '  %-20s %s (401=期望值, 匿名就该被拒)\n' "/api/dataset-paths" \
    "$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:8005/api/dataset-paths")"
echo "--- /api/datasets/* 与 /api/fs/* 路由 ---"
curl -s http://127.0.0.1:8005/openapi.json \
    | "$RDS_PYTHON" -c 'import json,sys; p=json.load(sys.stdin)["paths"]; [print(f"  {m.upper():6} {k}") for k in sorted(p) if "/datasets/" in k or "/fs/" in k for m in p[k]]'

#!/usr/bin/env bash

set -Eeuo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE_FILE="${PROJECT_DIR}/docker-compose.yml"

DEV_SERVICES=(
    database
    seaweedfs
    redis
    api-server
    frontend
    fake-oauth
    rds-backend
)

show_menu() {
    cat <<'EOF'
Embodatahub 本地开发环境

请选择操作：
  1) 启动开发环境
  2) 构建镜像并启动
  3) 启动并监听代码变更
  0) 退出
EOF
}

check_prerequisites() {
    if [[ ! -f "${PROJECT_DIR}/.env" ]]; then
        echo "缺少 .env 文件，请先根据 .env.example 创建本地配置。" >&2
        exit 1
    fi

    if ! docker info >/dev/null 2>&1; then
        echo "Docker 未运行或当前用户无权访问 Docker。请先启动 Docker。" >&2
        exit 1
    fi

    if [[ ! -f "${PROJECT_DIR}/google-service-account.json" ]]; then
        echo "提示：未找到 google-service-account.json；本脚本不会启动 queue-consumer。"
    fi
}

start_development() {
    local mode="$1"
    local compose_args=(
        -f "${COMPOSE_FILE}"
        up
    )

    case "${mode}" in
        normal)
            compose_args+=(--detach)
            ;;
        build)
            compose_args+=(--build --detach)
            ;;
        watch)
            compose_args+=(--watch)
            ;;
        *)
            echo "未知启动模式: ${mode}" >&2
            return 2
            ;;
    esac

    echo "启动服务: ${DEV_SERVICES[*]}"
    docker compose "${compose_args[@]}" "${DEV_SERVICES[@]}"

    if [[ "${mode}" != "watch" ]]; then
        echo
        echo "主应用:       http://localhost:8003"
        echo "RDS Vue:      已集成在主应用中"
        echo "独立预览:     docker compose --profile rds-preview up -d rds-frontend-vue"
        echo "查看日志:     docker compose -f docker-compose.yml logs -f"
    fi
}

while true; do
    show_menu
    read -r -p "输入选项: " choice

    case "${choice}" in
        1)
            check_prerequisites
            start_development normal
            ;;
        2)
            check_prerequisites
            start_development build
            ;;
        3)
            check_prerequisites
            start_development watch
            ;;
        0)
            echo "已退出。"
            exit 0
            ;;
        *)
            echo "无效选项，请输入 1、2、3 或 0。"
            ;;
    esac

    echo
done

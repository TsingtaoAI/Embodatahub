# Vue 前端构建与回退

Vue 应用与 React 应用位于不同目录。默认 Docker 构建目标仍为 React：

```sh
docker build -f docker/rds-frontend.Dockerfile -t rds-frontend:react .
```

Vue 生产构建使用同一宿主入口 `/rds-app/`，并可通过构建参数生成独立镜像：

```sh
docker build --build-arg RDS_WEB_APP=web-vue \
  -f docker/rds-frontend.Dockerfile -t rds-frontend:vue .
```

公开 Nginx 的部署脚本默认挂载 React 构建产物。构建并验收 Vue 产物后，可通过
`RDS_WEB_APP=web-vue` 让脚本挂载 `apps/web-vue/dist`。构建产物位于其
`rds-app/` 子目录，且资源 URL 带 `/rds-app/` 前缀，和现有
`deploy/public/default.conf` 的入口及静态资源规则对应。

回退时重新运行部署脚本并设置 `RDS_WEB_APP=web`，它会挂载
`apps/web/dist`。Docker 部署则改用 `rds-frontend:react` 镜像。React 源码及默认
构建目标保留在 `apps/web`；生产默认值只有在 Vue 功能验收完成后才调整。

迁移基线记录于仓库提交 `df5f7222950439d9d8aca877b93f85b2d18faf98`；该提交中的
`robot-data-studio/apps/web` 是 React 回退源码。部署时应分别保留 React 与 Vue
镜像标签，回退无需改动工作树中的 Vue 代码。

部署脚本会重建名为 `rslstudio-public` 的容器，应在目标主机使用前确认新构建已
同步且验收完成。本文说明构建选择与回退路径，不代表已经在生产主机执行切换。

## 本地隔离容器检查

2026-12-10 使用 `RDS_WEB_APP=web-vue` 构建 `rds-frontend:vue-migration`，并在临时
Docker 容器中通过 `/rds-app/` 读取页面。入口引用 `/rds-app/assets/...`；JS 返回
`200 application/javascript`，Rerun WASM 返回 `200 application/wasm`。容器在检查后
自动删除。公开 Nginx 的 API 请求由 `deploy/public/default.conf` 转发到后端，独立
前端镜像不承载 API 代理；尚需在公开 Nginx 与后端组合环境完成 API/SSE 验收。

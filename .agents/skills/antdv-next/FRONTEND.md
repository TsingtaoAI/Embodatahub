# Frontend Standards (this repository)

> Project-specific rules layered on top of the generated Antdv Next reference docs in this skill.

## Target architecture

The main app (`frontend/`, `rslstudio-frontend`) is a 2B desktop admin console. Its target UI stack is **antdv-next + @antdv-vue/pro-layout**. Quasar remains only as the legacy shell/components during incremental migration.

- Do **not** add new `q-*` components, `$q.*` plugin calls, or `quasar` imports in new or modified code unless explicitly asked to preserve legacy behavior.
- Do **not** replace the Quasar main layout (`frontend/src/layouts/main-layout/`) as part of a feature task; use `PageContainer` from `@antdv-vue/pro-layout` for the page header and content wrapper.
- Quality inspection in the main frontend is a standalone, self-contained module under `frontend/src/components/quality/`: `task-quality-panel.vue` plus `workbench/` (copied quality components, composables, api client, i18n and styles). `quality-inspection-drawer.vue` renders it with its own footer actions and dialogs. Do not import RDS app-shell/quality internals from `@robot-data-studio/web-vue`; the only shared RDS export is `@robot-data-studio/web-vue/rerun-viewer` for `@rerun-io/web-viewer`. Reserve `@robot-data-studio/web-vue/embedded` for the full RDS page.

## Global configuration

- `ConfigProvider` belongs **only** in `frontend/src/app.vue` (theme tokens: `colorPrimary: '#0F62FE'`, `borderRadius: 8`). Never wrap individual pages in `ConfigProvider`.
- `:deep()` in scoped styles for antdv-next internal classes; use an unscoped style block only for teleported content such as Drawer wrappers.

## Directory and layering rules

```
frontend/src/pages/<feature>/<name>-page.vue      # composition + routing only
frontend/src/components/<feature>/*.vue           # presentational components
frontend/src/composables/use-<feature>.ts         # state, filters, stats, actions
frontend/src/services/<feature>-display.ts        # labels, status/dataset metadata
frontend/src/services/queries/<feature>.ts        # API fetching and aggregation
frontend/src/router/routes.ts                     # centralized dynamic imports
```

- Pages are grouped by function under `frontend/src/pages/`: `account`, `actions`, `access`, `admin`, `collection`, `dashboard`, `data`, `entry`, `monitoring`, `projects`, `quality`, `studios`, `system`. Put new pages in the matching feature directory and update `routes.ts`.
- Keep page files thin: data loading in `services/queries`, domain labels/mappings in `services/*-display.ts`, view state in `composables`, and rendering in `components/<feature>/`.
- Reusable dialogs/drawers live in `components/<feature>/` with `v-model:open` and explicit emits; the page owns navigation and route coordination.
- `frontend/vitest.config.ts` mirrors the Quasar/tsconfig aliases (`pages`, `components`, `layouts`, `boot`, `assets`, `app`, `src`).

## Component usage

- Build UI with antdv-next / ProLayout components (`PageContainer`, `Card`, `Row`, `Col`, `Statistic`, `Segmented`, `InputSearch`, `Select`, `Table`, `Tag`, `Progress`, `Alert`, `Empty`, `Skeleton`, `Tooltip`, `Drawer`, `Button`, `Space`, `Flex`, `Typography*`). Avoid hand-written raw tables, form controls, or unnecessary wrapper markup.
- Look up exact props/events/slots in `references/components/<name>/docs.md` and its `demo/` files; design tokens are in `references/global-token.md`.
- Keep related behavior cohesive and dependencies minimal; do not duplicate validation or business rules across layers.

## Development environment notes

- The dev server runs in Docker container `embodatahub-frontend` on port 8003. `frontend/src` is bind-mounted, but `frontend/node_modules` is a named volume. Adding a workspace dependency requires copying the updated `package.json`, `pnpm-lock.yaml`, and `pnpm-workspace.yaml` into the container, running `pnpm install --filter rslstudio-frontend --no-frozen-lockfile`, and restarting the container; otherwise Vite reports `Failed to resolve import`.
- Checks: Prettier, ESLint, `vue-tsc --noEmit -p frontend/tsconfig.json`, and `vitest run --config vitest.config.ts` for touched tests. Note that `vue-tsc` has pre-existing errors in untouched legacy files; filter diagnostics for changed files.

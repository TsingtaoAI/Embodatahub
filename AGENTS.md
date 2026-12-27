# Repository Guidelines

## Project Structure & Module Organization

This is a pnpm workspace. `frontend/` contains the Vue 3 and Quasar application; `backend/` contains the NestJS API and database migrations. Shared TypeScript code and DTOs live under `packages/`; `queueConsumer/` handles background work. `robot-data-studio/` contains the Python API and libraries, the embedded Vue app in `apps/web-vue/`, and the legacy React app in `apps/web/`. Tests live alongside their components, notably in `backend/tests/` and `robot-data-studio/tests/`. Shared audit schemas and fixtures are in `contracts/`; deployment configuration and scripts are in `docker-compose*.yml`, `deploy/`, and `scripts/`.

## Build, Test, and Development Commands

Use Node.js 22 or newer and the pnpm version pinned in `package.json`.

- `pnpm install` installs workspace dependencies.
- `pnpm run start:infra` starts PostgreSQL, SeaweedFS, and Redis.
- `pnpm --filter rslstudio-frontend build` builds the main frontend.
- `pnpm --filter rslstudio-backend build` builds the backend.
- `pnpm run type-check` checks TypeScript project references.
- `cd robot-data-studio && pytest -q` runs Python tests; install the project's development dependencies first.
- `pnpm --filter @robot-data-studio/web-vue test` runs the embedded Vue app's Vitest suite.

Root and package development-mode scripts may be intentionally blocked on the deployment machine; consult `scripts/start-dev.sh` and the RDS README for the appropriate environment.

## Coding Style & Naming Conventions

Follow existing module boundaries and keep changes focused. Prettier uses four-space indentation, single quotes, and trailing commas; use `pnpm run prettier:check` and `pnpm run lint:check` for non-mutating checks. Python uses four-space indentation and Ruff with a 100-character line limit; run `ruff check apps packages tests scripts` from `robot-data-studio/`. Use descriptive names and explicit control flow.

## Code Design Standards

- Implement only behavior required by the current task and its approved spec. Keep adjacent findings out of the patch unless the user approves expanding scope.
- Prefer the existing module boundaries and patterns. Add an abstraction only for a demonstrated need in the current requirements; avoid speculative extension points, compatibility layers, fallback paths, and broad refactors.
- Apply object-oriented design where objects clarify domain responsibilities and behavior; give each class a focused purpose and maintain its invariants.
- Keep related behavior together and dependencies minimal. Define clear boundaries between domain logic, API handlers, persistence, and UI; communicate through explicit interfaces or data contracts.
- Organize code into cohesive modules with small, readable functions. Prefer descriptive names and straightforward control flow; do not compress business logic into dense expressions.
- Validate untrusted input at the owning trust boundary and enforce each domain invariant in its owning module. Avoid repeating the same validation across layers, speculative defensive branches, catch-all exception handling, and retries or fallback values that the task/spec does not require. Handle documented failures explicitly with useful context; do not silently hide errors or invent success values.
- Avoid overdesign. Introduce abstractions, extension points, and compatibility paths only for demonstrated needs; reuse existing patterns when they fit and keep the implementation proportional to the problem.
- Keep API handlers focused on request/response coordination, domain services on business decisions, persistence modules on storage, and UI components on presentation. Use explicit contracts between layers instead of duplicating business rules.

## Frontend Component Standards

- Use the `/antdv-next` skill before writing or changing `antdv-next` components in `robot-data-studio/apps/web-vue/`.
- Build UI with `antdv-next` standard components and the project's existing composition patterns. Do not hand-write raw tables, form controls, or unnecessary wrapper `div`/`span` markup when an `antdv-next` component or slot covers the need; keep custom markup limited to genuine layout and styling requirements.

## Testing Guidelines

Use Jest for backend tests, pytest for RDS Python code, and Vitest for the Vue app. Name TypeScript tests `*.test.ts` and Python tests `test_*.py`. Add focused coverage for changed behavior and boundary cases; run the relevant suite and report failures or environment-dependent skips. No repository-wide coverage threshold is specified.

## Commit & Pull Request Guidelines

Recent commits commonly use concise, imperative subjects, often with `feat:`, `fix:`, or `chore:` prefixes. Pull requests should describe the behavior change, list verification performed, link relevant issues, and include screenshots for visible UI changes. Call out migrations and configuration changes.

## Local Configuration

Use `.env.example` as a starting point; do not commit credentials or machine-specific data. `local/` and `openspec/` are ignored: keep their contents local unless the repository owner explicitly requests otherwise.

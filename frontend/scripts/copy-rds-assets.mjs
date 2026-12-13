import { copyFile, mkdir, realpath } from 'node:fs/promises'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const frontendRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const repoRoot = resolve(frontendRoot, '..')
const packageDirectory = await realpath(resolve(
  repoRoot,
  'robot-data-studio/apps/web-vue/node_modules/@rerun-io/web-viewer',
))

const destination = resolve(frontendRoot, 'public/rerun')
await mkdir(destination, { recursive: true })
for (const asset of ['re_viewer.js', 're_viewer_bg.wasm']) {
  await copyFile(resolve(packageDirectory, asset), resolve(destination, asset))
  console.log(`Prepared Rerun asset: ${asset}`)
}

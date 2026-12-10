import { copyFile, mkdir } from 'node:fs/promises'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const appRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const sourceDirectory = resolve(appRoot, 'node_modules/@rerun-io/web-viewer')
const destinationDirectory = resolve(appRoot, 'public/rerun')
const assets = ['re_viewer.js', 're_viewer_bg.wasm']

await mkdir(destinationDirectory, { recursive: true })
for (const asset of assets) {
  await copyFile(resolve(sourceDirectory, asset), resolve(destinationDirectory, asset))
  console.log(`Prepared Rerun asset: ${asset}`)
}

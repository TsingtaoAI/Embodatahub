import { lstat, mkdir, symlink, unlink } from 'node:fs/promises'
import { dirname, relative, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const frontendRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const linkPath = resolve(frontendRoot, 'node_modules/@robot-data-studio/web-vue')
const modulePath = resolve(frontendRoot, '../robot-data-studio/apps/web-vue')

await mkdir(dirname(linkPath), { recursive: true })
try {
  const current = await lstat(linkPath)
  if (!current.isSymbolicLink()) {
    throw new Error(`${linkPath} exists and is not a symlink`)
  }
  await unlink(linkPath)
} catch (error) {
  if (error?.code !== 'ENOENT') throw error
}

await symlink(relative(dirname(linkPath), modulePath), linkPath, 'dir')
console.log('Linked the RDS Vue module into the main frontend workspace.')

import type { ScannedDataset } from '../api'

export function formatBytes(bytes: number) {
  if (bytes < 1024) return `${bytes} B`
  const units = ['KB', 'MB', 'GB', 'TB']
  let value = bytes / 1024
  let unit = 0
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024
    unit++
  }
  return `${value.toFixed(1)} ${units[unit]}`
}
export function toCsv(rows: ScannedDataset[]) {
  const headers = [
    'name',
    'path',
    'kind',
    'format',
    'size_bytes',
    'total_episodes',
    'total_frames',
    'fps',
    'duration_seconds',
    'cameras',
  ]
  const cell = (value: unknown) => {
    const s = value == null ? '' : String(value)
    return /[",\n]/.test(s) ? `"${s.replaceAll('"', '""')}"` : s
  }
  return [
    headers.join(','),
    ...rows.map((r) =>
      [
        r.name,
        r.path,
        r.kind,
        r.format_label ?? r.format,
        r.size_bytes,
        r.total_episodes,
        r.total_frames,
        r.fps,
        r.duration_seconds,
        r.video_keys.join('|'),
      ]
        .map(cell)
        .join(','),
    ),
  ].join('\n')
}

export function downloadCsv(filename: string, content: string) {
  const blob = new Blob(['\uFEFF', content], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  document.body.append(anchor)
  anchor.click()
  anchor.remove()
  URL.revokeObjectURL(url)
}

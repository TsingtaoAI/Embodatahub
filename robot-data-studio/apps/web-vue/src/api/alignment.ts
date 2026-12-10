import { apiUrl, fetchWithAuth } from './client'

export interface AlignmentModel {
  id: string
  display_name: string
  description: string
  file_size_mb: number
  required: boolean
  cached: boolean
}

export interface TemporalAlignmentResult {
  alignment_score?: number
  total_duration_s?: number
  aligned_frame_count?: number
  sensor_stats?: Record<string, { native_fps: number; sample_count: number; coverage_ratio: number }>
  issues?: Array<{ severity: string; sensor: string; detail: string }>
}

async function alignmentRequest(path: string, options?: RequestInit) {
  const response = await fetchWithAuth(apiUrl(`/api/alignment${path}`), options)
  if (!response.ok) {
    const body = await response.json().catch(() => ({}))
    throw new Error(body.detail ?? response.statusText ?? 'Alignment request failed')
  }
  if (response.status === 204) return null
  return response.json()
}

export async function listAlignmentModels(): Promise<Record<string, AlignmentModel>> {
  const response = await alignmentRequest('/models')
  return response.models
}

export async function changeAlignmentModel(modelId: string, action: 'download' | 'remove') {
  await alignmentRequest(`/models/${encodeURIComponent(modelId)}/${action}`, { method: 'POST' })
}

export function runTemporalAlignment(request: unknown): Promise<TemporalAlignmentResult> {
  return alignmentRequest('/temporal', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
  })
}

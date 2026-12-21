import { request } from '../client'
import { queryString, type RequestOptions } from './types'

export interface FieldDictionaryResponse {
  status: string
  reason?: string | null
  dictionary_id?: string | null
  version?: string | null
  dictionary_version?: string | null
  is_current?: boolean
  historical?: boolean
  fields: Array<Record<string, unknown>>
  field_count: number
  selection?: Record<string, unknown>
  candidates?: Array<Record<string, unknown>>
  [key: string]: unknown
}

export interface FieldConsistencyResponse {
  status: string
  reason?: string | null
  dictionary_id?: string | null
  dictionary_version?: string | null
  evaluated_episodes?: number
  mismatches?: Array<Record<string, unknown>>
  limitations?: string[]
  source?: string
  selection?: Record<string, unknown>
  [key: string]: unknown
}

function base(projectId: string) {
  return `/api/projects/${encodeURIComponent(projectId)}`
}

export function getFieldDictionary(
  projectId: string,
  options: RequestOptions & { dictionaryId?: string; version?: string } = {},
) {
  const query = queryString({
    dictionary_id: options.dictionaryId,
    version: options.version,
  })
  return request<FieldDictionaryResponse>(`${base(projectId)}/field-dictionary${query}`, {
    signal: options.signal,
  })
}

export function getFieldConsistency(
  projectId: string,
  options: RequestOptions & { dictionaryId?: string; version?: string } = {},
) {
  const query = queryString({
    dictionary_id: options.dictionaryId,
    version: options.version,
  })
  return request<FieldConsistencyResponse>(`${base(projectId)}/field-consistency${query}`, {
    signal: options.signal,
  })
}

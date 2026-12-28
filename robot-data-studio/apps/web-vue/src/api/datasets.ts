import { normalizeFilesystemPath, request } from './client';
import type {
    HDF5FieldMapping,
    HDF5Structure,
    Project,
    ScanResult,
} from './types';

export function scanDatasets(path: string, limit = 500) {
    return request<ScanResult>('/api/datasets/scan', {
        method: 'POST',
        body: JSON.stringify({ path: normalizeFilesystemPath(path), limit }),
    });
}

export function loadDatasetContext(datasetId: string) {
    return request<Project>(
        `/api/datasets/${encodeURIComponent(datasetId)}/context`,
    );
}

export function loadCollectionTaskContext(taskId: string) {
    return request<Project>(
        `/api/collection-tasks/${encodeURIComponent(taskId)}/context`,
    );
}

export function inspectDataset(path: string) {
    return request<HDF5Structure>(
        `/api/datasets/inspect?path=${encodeURIComponent(normalizeFilesystemPath(path))}`,
    );
}

export function readFieldMap(path: string) {
    return request<HDF5FieldMapping>(
        `/api/datasets/fieldmap?path=${encodeURIComponent(normalizeFilesystemPath(path))}`,
    );
}

export function saveFieldMap(path: string, mapping: HDF5FieldMapping) {
    return request<{ fieldmap_path: string; episode_count: number }>(
        '/api/datasets/fieldmap',
        {
            method: 'PUT',
            body: JSON.stringify({
                path: normalizeFilesystemPath(path),
                mapping,
            }),
        },
    );
}

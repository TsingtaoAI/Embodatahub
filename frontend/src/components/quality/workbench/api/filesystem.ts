import { normalizeFilesystemPath, request } from './client';

export interface FsEntry {
    name: string;
    path: string;
    kind: 'dir' | 'hdf5';
    size_bytes: number;
    has_fieldmap: boolean;
}

export interface FsListing {
    path: string;
    parent: string | null;
    entries: FsEntry[];
    truncated: boolean;
}

/** 传空路径时后端从 samples 目录开始列。 */
export function listDirectory(path: string) {
    const cleaned = normalizeFilesystemPath(path);
    const query = cleaned ? `?path=${encodeURIComponent(cleaned)}` : '';
    return request<FsListing>(`/api/fs/list${query}`);
}

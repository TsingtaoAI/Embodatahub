import type { RdsCleaningSummaryDto } from '@rslstudio/api-dto/types/rds/rds-cleaning-summary.dto';
import type {
    RdsDatasetDto,
    RdsDatasetSummaryDto,
} from '@rslstudio/api-dto/types/rds/rds-dataset.dto';
import { AxiosResponse } from 'axios';
import axios from 'src/api/axios';

export interface RdsDatasetFilters {
    source?: string;
    fidelityStatus?: string;
    grade?: string;
    scene?: string;
    task?: string;
}

export interface CollectionTaskSummary {
    taskUuid: string;
    name: string;
    sourceType: string;
    status: string;
    progress: number;
    datasetUuid: string;
    datasetStatus: string;
    error?: string | null;
}

export const getCollectionTasksByProject = async (
    projectUuid: string,
): Promise<CollectionTaskSummary[]> => {
    const response = await axios.get<CollectionTaskSummary[]>(
        `/rds/projects/${projectUuid}/collection-tasks`,
    );
    return response.data;
};

export interface RdsEpisodeProvenance {
    episodeIndex: number;
    origin: string;
    provenanceRef: string | null;
    provenanceSha256: string | null;
    fidelityValue: number | null;
    fidelityStatus: string;
    fidelityReason: string | null;
    provenanceStatus: string;
    signals: Array<{
        signal: string;
        source: string;
        derivation: string;
        reference: string | null;
    }>;
}

export interface RdsArchiveBundleSummary {
    bundleId: string;
    datasetUuid: string;
    episodeIndex: number;
    status: 'complete' | 'incomplete' | 'legacy_unverified' | string;
    archiveStatus: 'archived' | 'failed' | string;
    bundleRef: string | null;
    bundleSha256: string | null;
    missingMembers: string[];
    error: string | null;
}

export interface RdsProjectCostReport {
    projectUuid: string;
    authorizationGrade: string | null;
    episodes: Array<{
        datasetUuid: string;
        episodeIndex: number;
        cost: number | null;
        costSource: 'measured' | 'estimated' | 'unrecorded';
    }>;
    totals: {
        projectTotal: number;
        measured: number;
        estimated: number;
        unrecordedCount: number;
    };
    calibrationStatus: 'calibrated' | 'uncalibrated';
    calibrationErrorMargin: number | null;
    budgetEvents: Array<{
        event: string;
        estimate?: number;
        budget?: number | null;
        actor?: { uuid?: string; name?: string; anonymous?: boolean };
        at?: string;
        accepted_at?: string;
    }>;
}

/** 获取项目下所有数据集质检摘要，可按来源、场景、任务筛选 */
export const getDatasetsByProject = async (
    projectUuid: string,
    filters: RdsDatasetFilters = {},
): Promise<RdsDatasetSummaryDto[]> => {
    const params = new URLSearchParams();
    if (filters.source) params.set('source', filters.source);
    if (filters.fidelityStatus)
        params.set('fidelityStatus', filters.fidelityStatus);
    if (filters.grade) params.set('grade', filters.grade);
    if (filters.scene) params.set('scene', filters.scene);
    if (filters.task) params.set('task', filters.task);
    const suffix = params.toString() ? `?${params.toString()}` : '';
    const response: AxiosResponse<RdsDatasetSummaryDto[]> = await axios.get<
        RdsDatasetSummaryDto[]
    >(`/rds/projects/${projectUuid}/datasets${suffix}`);
    return response.data;
};

export const getDatasetProvenance = async (
    uuid: string,
    filters: Pick<
        RdsDatasetFilters,
        'source' | 'fidelityStatus' | 'grade'
    > = {},
): Promise<{
    datasetUuid: string;
    authorizationGrade: string | null;
    excludedEpisodeCount: number;
    episodes: RdsEpisodeProvenance[];
}> => {
    const params = new URLSearchParams();
    if (filters.source) params.set('source', filters.source);
    if (filters.fidelityStatus)
        params.set('fidelityStatus', filters.fidelityStatus);
    if (filters.grade) params.set('grade', filters.grade);
    const suffix = params.toString() ? `?${params.toString()}` : '';
    const response = await axios.get(
        `/rds/datasets/${uuid}/provenance${suffix}`,
    );
    return response.data;
};

export const getArchiveBundles = async (
    projectUuid: string,
): Promise<RdsArchiveBundleSummary[]> => {
    const response = await axios.get<RdsArchiveBundleSummary[]>(
        `/rds/projects/${projectUuid}/archive-bundles`,
    );
    return response.data;
};

export const getProjectCosts = async (
    projectUuid: string,
): Promise<RdsProjectCostReport> => {
    const response = await axios.get<RdsProjectCostReport>(
        `/rds/projects/${projectUuid}/costs`,
    );
    return response.data;
};

export const downloadArchiveBundle = async (
    bundleId: string,
): Promise<Blob> => {
    const response = await axios.get<Blob>(
        `/rds/archive-bundles/${encodeURIComponent(bundleId)}/download`,
        { responseType: 'blob' },
    );
    return response.data;
};

/** 获取数据集详情 */
export const getRdsDataset = async (uuid: string): Promise<RdsDatasetDto> => {
    const response: AxiosResponse<RdsDatasetDto> =
        await axios.get<RdsDatasetDto>(`/rds/datasets/${uuid}`);
    return response.data;
};

/** 获取清洗摘要 */
export const getCleaningSummary = async (
    datasetUuid: string,
): Promise<RdsCleaningSummaryDto> => {
    const response: AxiosResponse<RdsCleaningSummaryDto> =
        await axios.get<RdsCleaningSummaryDto>(
            `/rds/datasets/${datasetUuid}/cleaning-summary`,
        );
    return response.data;
};

import type { RdsDatasetSummaryDto } from '@rslstudio/api-dto/types/rds/rds-dataset.dto';
import type { RdsDatasetDto } from '@rslstudio/api-dto/types/rds/rds-dataset.dto';
import type { RdsCleaningSummaryDto } from '@rslstudio/api-dto/types/rds/rds-cleaning-summary.dto';
import { AxiosResponse } from 'axios';
import axios from 'src/api/axios';

export interface RdsDatasetFilters {
    source?: string;
    scene?: string;
    task?: string;
}

/** 获取项目下所有数据集质检摘要，可按来源、场景、任务筛选 */
export const getDatasetsByProject = async (
    projectUuid: string,
    filters: RdsDatasetFilters = {},
): Promise<RdsDatasetSummaryDto[]> => {
    const params = new URLSearchParams();
    if (filters.source) params.set('source', filters.source);
    if (filters.scene) params.set('scene', filters.scene);
    if (filters.task) params.set('task', filters.task);
    const suffix = params.toString() ? `?${params.toString()}` : '';
    const response: AxiosResponse<RdsDatasetSummaryDto[]> =
        await axios.get<RdsDatasetSummaryDto[]>(
            `/rds/projects/${projectUuid}/datasets${suffix}`,
        );
    return response.data;
};

/** 获取数据集详情 */
export const getRdsDataset = async (
    uuid: string,
): Promise<RdsDatasetDto> => {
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

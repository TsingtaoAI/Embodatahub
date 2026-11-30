import type {
    UsageEventsDto,
    UsageQueryDto,
} from '@rslstudio/api-dto/types/usage/usage-event.dto';
import type { UsageModulesDto } from '@rslstudio/api-dto/types/usage/usage-page-view.dto';
import type { UsageStatsDto } from '@rslstudio/api-dto/types/usage/usage-stats.dto';
import axios from 'src/api/axios';

/**
 * 使用记录。`/usage/events` 与 `/usage/stats` 后端挂 `@AdminOnly()`; beacon 与
 * `/usage/modules` 任何登录用户都能打。
 */

/** 页面浏览 beacon: 只上报路由 path, **模块名由服务端解析**(客户端报的不作数)。 */
export const reportPageView = async (path: string): Promise<void> => {
    await axios.post('/usage/page-view', { path });
};

export const getUsageEvents = async (
    query: UsageQueryDto,
): Promise<UsageEventsDto> => {
    const response = await axios.get<UsageEventsDto>('/usage/events', {
        params: query,
    });
    return response.data;
};

export const getUsageStats = async (days: number): Promise<UsageStatsDto> => {
    const response = await axios.get<UsageStatsDto>('/usage/stats', {
        params: { days },
    });
    return response.data;
};

export const getUsageModules = async (): Promise<UsageModulesDto> => {
    const response = await axios.get<UsageModulesDto>('/usage/modules');
    return response.data;
};

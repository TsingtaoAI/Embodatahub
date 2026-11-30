import type {
    SettingsGroupDto,
    SettingsGroupsDto,
} from '@rslstudio/api-dto/types/settings/settings-group.dto';
import type { TestChannelResponseDto } from '@rslstudio/api-dto/types/settings/test-channel.dto';
import type { VerificationChannel } from '@rslstudio/api-dto/types/verification.dto';
import axios from 'src/api/axios';

/**
 * 管理员设置。四条接口后端都挂 `@AdminOnly()`, 非管理员会拿到 403 ——
 * 前端隐藏菜单只是别让人点了必然 403, 真正的闸在后端。
 */

export const getSettingsGroups = async (): Promise<SettingsGroupsDto> => {
    const response = await axios.get<SettingsGroupsDto>('/settings/groups');
    return response.data;
};

export const getSettingsGroup = async (
    group: string,
): Promise<SettingsGroupDto> => {
    const response = await axios.get<SettingsGroupDto>(
        `/settings/groups/${group}`,
    );
    return response.data;
};

/**
 * `values` 只放**真正改过**的字段: 缺席 = 不动, 空串 = 清除覆盖(回落 .env/默认值),
 * 有值 = 写入。值一律按字符串传, 类型由后端按注册表解释。
 */
export const updateSettingsGroup = async (
    group: string,
    values: Record<string, string>,
): Promise<SettingsGroupDto> => {
    const response = await axios.put<SettingsGroupDto>(
        `/settings/groups/${group}`,
        { values },
    );
    return response.data;
};

/** 用当前凭证真发一条, 不签发验证码; 60 秒冷却, 冷却期内后端回 429。 */
export const testSendingChannel = async (
    channel: VerificationChannel,
    target: string,
): Promise<TestChannelResponseDto> => {
    const response = await axios.post<TestChannelResponseDto>(
        '/settings/verification/test',
        { channel, target },
    );
    return response.data;
};

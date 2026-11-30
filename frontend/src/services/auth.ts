import type { AvailableProvidersDto } from '@rslstudio/api-dto/types/available-providers.dto';
import type { CurrentAPIUserDto } from '@rslstudio/api-dto/types/user/current-api-user.dto';
import type {
    SendCodeResponseDto,
    VerificationChannel,
    VerificationPurpose,
} from '@rslstudio/api-dto/types/verification.dto';
import axios from 'src/api/axios';
import { i18n } from 'src/boot/i18n';
import { getMe } from 'src/services/queries/user';
import ENV from '../environment';

let userCache: CurrentAPIUserDto | null = null;
let isFetchingUser = false;
let userFetchPromise: Promise<CurrentAPIUserDto | null> | null = null;

export const getUser = async (): Promise<CurrentAPIUserDto | null> => {
    if (userCache !== null) {
        return userCache;
    }
    if (isFetchingUser) {
        return userFetchPromise;
    }
    isFetchingUser = true;
    userFetchPromise = getMe()
        .then((userData) => {
            userCache = userData;
            isFetchingUser = false;
            return userData;
        })
        .catch(() => {
            isFetchingUser = false;
            return null;
        });

    return userFetchPromise;
};

export const isAuthenticated = async (): Promise<boolean> => {
    const user = await getUser();
    return user !== null;
};

export function logout() {
    userCache = null;
    isFetchingUser = false;
    userFetchPromise = null;
    return new Promise((resolve, reject) => {
        axios
            .post('/auth/logout')
            .then(() => {
                // reload the page to clear the cache
                globalThis.location.reload();
            })
            .catch(() => {
                reject(new Error(i18n.global.t('auth.logoutFailed')));
            });
    });
}

export const login = (provider: string): void => {
    globalThis.location.href = `${ENV.BACKEND_URL}/auth/${provider}`;
};

export const loginWithEmail = async (
    email: string,
    password: string,
): Promise<void> => {
    await axios.post('/auth/login', { email, password });
};

/**
 * 邮箱+密码注册。`phone` 是选填的, 留空时**整个字段不发** ——
 * 后端的 IsOptional 只放过 null/undefined, 空串会照样走进校验。
 */
export const registerWithEmail = async (
    name: string,
    email: string,
    password: string,
    phone?: string,
): Promise<void> => {
    const body: Record<string, string> = { name, email, password };
    if (phone) {
        body.phone = phone;
    }
    await axios.post('/auth/register', body);
};

export const getAvailableProviders =
    async (): Promise<AvailableProvidersDto> => {
        const response = await axios.get<AvailableProvidersDto>(
            '/auth/available-providers',
        );
        return response.data;
    };

/**
 * 申请一条验证码。`target` 原样发出即可 —— 归一化(手机号补 +86、邮箱转小写)在后端做。
 *
 * 通道没开时后端回 503, 冷却期内回 429, 注册用途下目标已被占用回 409;
 * 三种情况的 `message` 都是给人看的, 直接弹出来最省事。
 */
export const sendCode = async (
    channel: VerificationChannel,
    target: string,
    purpose: VerificationPurpose,
): Promise<SendCodeResponseDto> => {
    const response = await axios.post<SendCodeResponseDto>('/auth/send-code', {
        channel,
        target,
        purpose,
    });
    return response.data;
};

export const loginWithCode = async (
    channel: VerificationChannel,
    target: string,
    code: string,
): Promise<void> => {
    await axios.post('/auth/login-with-code', { channel, target, code });
};

export const registerWithCode = async (payload: {
    name: string;
    channel: VerificationChannel;
    target: string;
    code: string;
    // `| undefined` 是显式的: 前端开了 exactOptionalPropertyTypes, 只写 `password?: string`
    // 会让「调用方传一个 undefined」变成类型错误。
    password?: string | undefined;
    email?: string | undefined;
}): Promise<void> => {
    // 空串不算「没填」——后端的 @IsOptional 只放过 undefined, 所以空字段要整个摘掉。
    const body: Record<string, string> = {
        name: payload.name,
        channel: payload.channel,
        target: payload.target,
        code: payload.code,
    };
    if (payload.password) body.password = payload.password;
    if (payload.email) body.email = payload.email;
    await axios.post('/auth/register-with-code', body);
};

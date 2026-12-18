import * as process from 'node:process';

/**
 * Ensures extracted environment variable is a string
 *
 * @param value - extracted environment variable
 * @returns environment variable as string
 */
function asString(value: string | undefined): string {
    if (value === undefined) {
        const message = 'The environment variable cannot be "undefined".';
        throw new Error(message);
    }

    return value;
}

/**
 * Ensures extracted environment variable is a number
 *
 * @param value - extracted environment variable
 * @returns environment variable as integer
 */
// eslint-disable-next-line @typescript-eslint/no-unused-vars
function asNumber(value: string | undefined): number {
    const stringValue = asString(value);
    const numberValue = Number.parseFloat(stringValue);

    if (Number.isNaN(numberValue)) {
        const message = `The environment variable has to hold a stringified number value - not ${stringValue}`;
        throw new Error(message);
    }

    return numberValue;
}

/**
 * Ensures extracted environment variable is a boolean
 *
 * @param value - extracted environment variable
 * @returns environment variable as boolean
 */
function asBoolean(value: string | undefined): boolean {
    const stringVariable = asString(value);
    if (!(stringVariable === 'true' || stringVariable === 'false')) {
        const message = `The environment variable has to hold a stringified boolean value - not ${stringVariable}`;
        throw new Error(message);
    }
    return stringVariable === 'true';
}

/**
 * Ensures extracted environment variable is one of the provided values
 *
 * @param value - extracted environment variable
 * @param valueList - list of possible values
 * @returns environment variable
 */
// eslint-disable-next-line @typescript-eslint/no-unused-vars
function asOneOf<T extends string | number>(value: T, valueList: T[]): T {
    if (!valueList.includes(value)) {
        const message = `The environment variable must be one of the following: ${valueList.join(
            ',',
        )} - not ${value.toString()}`;
        throw new Error(message);
    }
    return value;
}

export default {
    /**
     * @returns Url of graphql backend endpoint
     * @example http://localhost:3000/graphql
     */
    get BACKEND_URL(): string {
        // 始终使用同源相对路径，由 Vite devServer proxy 转发 API 请求到后端
        // 避免 HTTPS 页面直接请求 HTTP 后端导致 Mixed Content 被拦截
        if (globalThis.window !== undefined) {
            return '';
        }
        const configuredUrl = import.meta.env.BACKEND_URL;
        return configuredUrl ?? 'http://localhost:3000';
    },

    get VERSION(): string {
        // eslint-disable-next-line @typescript-eslint/no-unsafe-argument
        return asString(import.meta.env.VITE_QUASAR_VERSION ?? '0.0.0');
    },

    /**
     * @returns whether this build is a production build
     */
    get VUE_APP_PRODUCTION(): boolean {
        return asBoolean(process.env.VUE_APP_PRODUCTION);
    },
    /**
     * @returns whether application is in DEV mode
     */
    get DEV(): boolean {
        return asBoolean(process.env.DEV);
    },

    get USE_FAKE_OAUTH_FOR_DEVELOPMENT(): boolean {
        return asBoolean(
            // eslint-disable-next-line @typescript-eslint/no-unsafe-argument
            import.meta.env.VITE_USE_FAKE_OAUTH_FOR_DEVELOPMENT ?? 'false',
        );
    },

    get DOCS_URL(): string {
        return asString(
            // eslint-disable-next-line @typescript-eslint/no-unsafe-argument
            import.meta.env.VITE_DOCS_URL ?? 'https://docs.rslstudio.com',
        );
    },
    get S3_ENDPOINT(): string {
        const endpoint = import.meta.env.VITE_S3_ENDPOINT as string | undefined;
        if (endpoint) {
            return asString(endpoint);
        }

        // 使用与主页面相同的主机名，支持本地和远程访问
        if (globalThis.window !== undefined) {
            const hostname = globalThis.location.hostname;
            const host = (hostname === 'localhost' || hostname === '127.0.0.1')
                ? 'localhost'
                : hostname;
            return `http://${host}:9000`;
        }

        return asString('http://localhost:9000');
    },

    /**
     * @returns URL of the Robot Data Studio frontend
     * @example http://localhost:15174/rds-app/
     */
    get RDS_FRONTEND_URL(): string {
        if (globalThis.window !== undefined) {
            // 生产:子应用由主站 nginx 挂在同源 /rds/ 下;dev:Vue RDS 独立跑在 :15174/rds-app/
            if (!import.meta.env.DEV) return `${globalThis.location.origin}/rds-app/`;
            const protocol = globalThis.location.protocol;
            const hostname = globalThis.location.hostname;
            // 本地访问用 localhost，远程访问用相同 hostname
            const host = (hostname === 'localhost' || hostname === '127.0.0.1')
                ? 'localhost'
                : hostname;
            return `${protocol}//${host}:15174/rds-app/`;
        }
        return asString(
            import.meta.env.VITE_RDS_FRONTEND_URL ?? 'http://localhost:15174/rds-app/',
        );
    },

    /** @returns URL of the legacy React Robot Data Studio frontend */
    get RDS_REACT_FRONTEND_URL(): string {
        if (globalThis.window !== undefined) {
            if (!import.meta.env.DEV) return `${globalThis.location.origin}/rds-react/`;
            const protocol = globalThis.location.protocol;
            const hostname = globalThis.location.hostname;
            const host = (hostname === 'localhost' || hostname === '127.0.0.1')
                ? 'localhost'
                : hostname;
            return `${protocol}//${host}:5173/rds-app/`;
        }
        return asString(
            import.meta.env.VITE_RDS_REACT_FRONTEND_URL ?? 'http://localhost:5173/rds-app/',
        );
    },

    /**
     * @returns URL of the Spark Studio frontend
     * @example https://localhost:5174
     */
    get SPARK_STUDIO_URL(): string {
        if (globalThis.window !== undefined) {
            // 生产:子应用由主站 nginx 挂在同源 /spark/ 下;dev:Spark 独立跑在 :5174
            if (!import.meta.env.DEV) return `${globalThis.location.origin}/spark/`;
            const protocol = globalThis.location.protocol;
            const hostname = globalThis.location.hostname;
            // 本地访问用 localhost，远程访问用相同 hostname
            const host = (hostname === 'localhost' || hostname === '127.0.0.1')
                ? 'localhost'
                : hostname;
            return `${protocol}//${host}:5174`;
        }
        return asString(
            import.meta.env.VITE_SPARK_STUDIO_URL ?? 'https://localhost:5174',
        );
    },

    /**
     * 20 人机械臂仿真课堂（独立进程, 自带学号登录, 主站 nginx 挂在 /classroom/ 下）
     * @returns URL of the classroom simulation app
     * @example https://localhost:8020
     */
    get CLASSROOM_URL(): string {
        if (globalThis.window !== undefined) {
            // 生产: 同源 /classroom/; dev: 课堂服务直连 :8020 (自带登录页)
            if (!import.meta.env.DEV) return `${globalThis.location.origin}/classroom/`;
            const protocol = globalThis.location.protocol;
            const hostname = globalThis.location.hostname;
            const host = (hostname === 'localhost' || hostname === '127.0.0.1')
                ? 'localhost'
                : hostname;
            return `${protocol}//${host}:8020/`;
        }
        return asString(
            import.meta.env.VITE_CLASSROOM_URL ?? 'http://localhost:8020/',
        );
    },
};

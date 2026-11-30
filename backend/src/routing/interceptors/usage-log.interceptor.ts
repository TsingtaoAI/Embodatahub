import { AuthenticatedUser } from '@/endpoints/auth/auth.types';
import { UsageLogService } from '@/services/usage/usage-log.service';
import {
    CallHandler,
    ExecutionContext,
    Injectable,
    NestInterceptor,
} from '@nestjs/common';
import { Request, Response } from 'express';
import { Observable } from 'rxjs';
import logger from '../../logger';

/**
 * 使用记录的**写操作**钩子。
 *
 * 为什么是拦截器而不是中间件: 中间件跑在 guard **之前**, 而浏览器用户的 `request.user`
 * 是 JWT guard 在路由阶段才填的(`APIKeyResolverMiddleware` 只认 CLI key) —— 放中间件里
 * 永远拿不到登录用户。拦截器在 guard 之后执行, 这里才有 `request.user`。
 *
 * 只记写操作(POST/PUT/PATCH/DELETE): 读操作由前端页面 beacon 覆盖, 而 GET 里混着搜索框
 * 输入和轮询这类高频噪音, 全记下来只会把表灌满。
 */
@Injectable()
export class UsageLogInterceptor implements NestInterceptor {
    constructor(private readonly usageLog: UsageLogService) {}

    /** 这些前缀下的写请求不记 —— `/usage/page-view` 本身是 POST, 不排除会一条变两条。 */
    private static readonly SKIP_PREFIXES = ['/usage'];

    /** URL 里这些参数的值一律不落库(可能带签名/token/凭证)。 */
    private static readonly SENSITIVE_QUERY_KEY =
        /(token|secret|password|passwd|signature|sig|key|credential|code|auth)/i;

    intercept(context: ExecutionContext, next: CallHandler): Observable<unknown> {
        try {
            const http = context.switchToHttp();
            const request = http.getRequest<Request & { user?: AuthenticatedUser }>();
            const method = request.method.toUpperCase();

            if (method === 'GET' || method === 'HEAD' || method === 'OPTIONS') {
                return next.handle();
            }

            const user = request.user?.user;
            if (user === undefined) return next.handle();

            const url = request.originalUrl;
            if (
                UsageLogInterceptor.SKIP_PREFIXES.some((prefix) =>
                    url.startsWith(prefix),
                )
            ) {
                return next.handle();
            }

            const startedAt = Date.now();
            const response = http.getResponse<Response>();

            // `finish` 才拿得到最终状态码; 在 tap 里读到的还是默认的 200。
            response.once('finish', () => {
                try {
                    this.usageLog.record({
                        userUuid: user.uuid,
                        userName: user.name,
                        userRole:
                            user.role === undefined
                                ? null
                                : String(user.role),
                        source: 'action',
                        path: this.sanitizeUrl(url),
                        method,
                        statusCode: response.statusCode,
                        durationMs: Date.now() - startedAt,
                    });
                } catch (error: unknown) {
                    logger.error('使用记录(action)写入失败', error);
                }
            });
        } catch (error: unknown) {
            // 旁路: 记录出问题绝不能影响正常请求
            logger.error('使用记录(action)钩子异常', error);
        }

        return next.handle();
    }

    /** 保留路径与参数名, 但把敏感参数的值打成 `***`; 值本身也截断。 */
    private sanitizeUrl(url: string): string {
        const [path, query] = url.split('?');
        if (query === undefined) return path;

        const sanitized = query
            .split('&')
            .filter((pair) => pair.length > 0)
            .map((pair) => {
                const [rawKey, rawValue] = pair.split('=');
                const key = rawKey ?? '';
                if (UsageLogInterceptor.SENSITIVE_QUERY_KEY.test(key)) {
                    return `${key}=***`;
                }
                return `${key}=${(rawValue ?? '').slice(0, 64)}`;
            })
            .join('&');

        return sanitized.length === 0 ? path : `${path}?${sanitized}`;
    }
}

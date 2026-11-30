import { OutputDto } from '@/decorators';
import { AuthService } from '@/services/auth.service';
import { UserService } from '@/services/user.service';
import { emailAvailable, smsAvailable } from '@/services/verification/config';
import { normalizePhone } from '@/services/verification/phone';
import {
    normalizeTarget,
    VerificationService,
} from '@/services/verification/verification.service';
import {
    AvailableProvidersDto,
    LoginDto,
    LoginWithCodeDto,
    RegisterDto,
    RegisterWithCodeDto,
    SendCodeDto,
    SendCodeResponseDto,
    type VerificationChannel,
} from '@rslstudio/api-dto';
import { UserEntity } from '@rslstudio/backend-common/entities/user/user.entity';
import env from '@rslstudio/backend-common/environment';
import { CookieNames, Providers } from '@rslstudio/shared';
import {
    BadRequestException,
    Body,
    ConflictException,
    Controller,
    Get,
    HttpCode,
    MethodNotAllowedException,
    Post,
    Req,
    Res,
    ServiceUnavailableException,
    UnauthorizedException,
    UseGuards,
} from '@nestjs/common';
import { JwtService } from '@nestjs/jwt';
import { AuthGuard } from '@nestjs/passport';
import { Request, Response } from 'express';
import { InvalidJwtTokenException } from './jwt.strategy';
import { LocalAuthService } from './local.strategy';
import { UserOnly } from './roles.decorator';

@Controller('auth')
export class AuthController {
    constructor(
        private authService: AuthService,
        private readonly jwtService: JwtService,
        private userService: UserService,
        private localAuthService: LocalAuthService,
        private verificationService: VerificationService,
    ) {}

    @Get('available-providers')
    @OutputDto(null)
    getAvailableProviders(): AvailableProvidersDto {
        return {
            google: !!env.GOOGLE_CLIENT_ID && !!env.GOOGLE_CLIENT_SECRET,
            github: !!env.GITHUB_CLIENT_ID && !!env.GITHUB_CLIENT_SECRET,
            fakeOauth: env.VITE_USE_FAKE_OAUTH_FOR_DEVELOPMENT,
            local: true,
            // 口径是「开关开了且凭证齐了」, 前端只按这两个字段决定要不要显示验证码入口。
            sms: smsAvailable(),
            emailCode: emailAvailable(),
        };
    }

    @Get('github')
    @UseGuards(AuthGuard('github'))
    async githubAuth(): Promise<void> {
        // Initiates the GitHub OAuth flow
        // OAuth is handled by the AuthGuard
    }

    @Get('fake-oauth')
    @UseGuards(AuthGuard(Providers.FakeOAuth))
    async fakeOAuth(): Promise<void> {
        // Initiates the GitHub OAuth flow
        // OAuth is handled by the AuthGuard
    }

    @Get('google')
    @UseGuards(AuthGuard('google'))
    async googleAuth(): Promise<void> {
        // Initiates the Google OAuth flow
        // OAuth is handled by the AuthGuard
    }

    @Get('github/callback')
    @UseGuards(AuthGuard('github'))
    @OutputDto(null) // TODO: type API response
    // eslint-disable-next-line @typescript-eslint/require-await
    async githubAuthCallback(
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        @Req() request: any,
        @Res() response: Response,
    ): Promise<void> {
        // eslint-disable-next-line @typescript-eslint/no-unsafe-argument
        this.handleAuthRedirect(request, response);
    }

    @Get('google/callback')
    @UseGuards(AuthGuard('google'))
    @OutputDto(null) // TODO: type API response
    googleAuthRedirect(
        @Req() request: Request,
        @Res() response: Response,
    ): void {
        this.handleAuthRedirect(request, response);
    }

    @Get('fake-oauth/callback')
    @UseGuards(AuthGuard(Providers.FakeOAuth))
    @OutputDto(null) // TODO: type API response
    fakeOAuthAuthRedirect(
        @Req() request: Request,
        @Res() response: Response,
    ): void {
        if (!env.VITE_USE_FAKE_OAUTH_FOR_DEVELOPMENT)
            throw new MethodNotAllowedException();
        this.handleAuthRedirect(request, response);
    }

    @Post('login')
    @HttpCode(200)
    @OutputDto(null)
    async loginLocal(
        @Body() loginDto: LoginDto,
        @Res({ passthrough: true }) response: Response,
    ): Promise<{ message: string }> {
        const user = await this.localAuthService.validateUser(
            loginDto.email,
            loginDto.password,
        );
        const tokens = this.authService.login(user);

        response.cookie(CookieNames.AUTH_TOKEN, tokens[CookieNames.AUTH_TOKEN], {
            httpOnly: false,
            secure: false,
            sameSite: 'lax',
        });
        response.cookie(
            CookieNames.REFRESH_TOKEN,
            tokens[CookieNames.REFRESH_TOKEN],
            {
                httpOnly: true,
                secure: false,
                sameSite: 'lax',
                maxAge: 30 * 24 * 60 * 60 * 1000,
            },
        );
        return { message: '登录成功' };
    }

    @Post('register')
    @HttpCode(201)
    @OutputDto(null)
    async registerLocal(
        @Body() registerDto: RegisterDto,
        @Res({ passthrough: true }) response: Response,
    ): Promise<{ message: string }> {
        // 选填手机号: 只归一化, 不校验通道可用性 —— 短信签名没过审、通道关着的时候
        // 也要能把它收下来(这正是这个字段存在的理由)。故不用 requireUsableTarget()。
        let phone: string | undefined;
        if (registerDto.phone) {
            const normalized = normalizePhone(registerDto.phone);
            if (!normalized) {
                throw new BadRequestException('手机号格式不正确');
            }
            phone = normalized;
        }

        const user = await this.authService.registerLocal(
            registerDto.name,
            registerDto.email,
            registerDto.password,
            phone,
        );
        const tokens = this.authService.login(user);

        response.cookie(CookieNames.AUTH_TOKEN, tokens[CookieNames.AUTH_TOKEN], {
            httpOnly: false,
            secure: false,
            sameSite: 'lax',
        });
        response.cookie(
            CookieNames.REFRESH_TOKEN,
            tokens[CookieNames.REFRESH_TOKEN],
            {
                httpOnly: true,
                secure: false,
                sameSite: 'lax',
                maxAge: 30 * 24 * 60 * 60 * 1000,
            },
        );
        return { message: '注册成功' };
    }

    /**
     * 发一条验证码。
     *
     * 这几个端点必须匿名可达(还没注册的人也要能拿到码), 所以不在版本中间件、也不在 nginx
     * 的 auth_request 覆盖范围内 —— 限流完全靠 VerificationService 里的冷却 + 当日上限。
     */
    @Post('send-code')
    @HttpCode(200)
    @OutputDto(null)
    async sendCode(@Body() sendCodeDto: SendCodeDto): Promise<SendCodeResponseDto> {
        const target = this.requireUsableTarget(sendCodeDto.channel, sendCodeDto.target);

        // 注册用途下先挡掉已存在的账号。口径与 /auth/register 的「该邮箱已被注册」一致,
        // 没有新增可枚举面。
        if (sendCodeDto.purpose === 'register') {
            const existing = await this.authService.findUserByTarget(
                sendCodeDto.channel,
                target,
            );
            if (existing) {
                throw new ConflictException(
                    sendCodeDto.channel === 'sms' ? '该手机号已被注册' : '该邮箱已被注册',
                );
            }
        }

        const { cooldownSeconds } = await this.verificationService.issue(
            sendCodeDto.purpose,
            sendCodeDto.channel,
            target,
        );
        return { sent: true, cooldownSeconds };
    }

    /** 凭验证码注册(手机号可不带邮箱、可不设密码 —— 之后凭验证码登录)。 */
    @Post('register-with-code')
    @HttpCode(201)
    @OutputDto(null)
    async registerWithCode(
        @Body() registerWithCodeDto: RegisterWithCodeDto,
        @Res({ passthrough: true }) response: Response,
    ): Promise<{ message: string }> {
        const target = this.requireUsableTarget(
            registerWithCodeDto.channel,
            registerWithCodeDto.target,
        );
        const verified = await this.verificationService.verify(
            'register',
            registerWithCodeDto.channel,
            target,
            registerWithCodeDto.code,
        );
        if (!verified) {
            throw new UnauthorizedException('验证码错误或已过期');
        }

        const user = await this.authService.registerWithCode({
            name: registerWithCodeDto.name,
            channel: registerWithCodeDto.channel,
            target,
            password: registerWithCodeDto.password,
            // 只有手机号那条路才要这个可选邮箱; 邮箱注册时 target 本身就是邮箱。
            email: registerWithCodeDto.email?.trim().toLowerCase() || undefined,
        });
        this.setAuthCookies(response, this.authService.login(user));
        return { message: '注册成功' };
    }

    /** 凭验证码登录(免密码)。 */
    @Post('login-with-code')
    @HttpCode(200)
    @OutputDto(null)
    async loginWithCode(
        @Body() loginWithCodeDto: LoginWithCodeDto,
        @Res({ passthrough: true }) response: Response,
    ): Promise<{ message: string }> {
        const target = this.requireUsableTarget(
            loginWithCodeDto.channel,
            loginWithCodeDto.target,
        );
        // 先验码再看账号, 且两种情况回同一句话 —— 否则这个端点就成了账号枚举器。
        const verified = await this.verificationService.verify(
            'login',
            loginWithCodeDto.channel,
            target,
            loginWithCodeDto.code,
        );
        const user = verified
            ? await this.authService.findUserByTarget(loginWithCodeDto.channel, target)
            : null;
        if (!verified || !user) {
            throw new UnauthorizedException('验证码错误或已过期');
        }

        // 走通了邮箱验证码 = 又证明了一次邮箱归属, 顺手补上时间戳(只作记录, 不是门槛)。
        if (loginWithCodeDto.channel === 'email') {
            await this.authService.markEmailVerified(user);
        }
        this.setAuthCookies(response, this.authService.login(user));
        return { message: '登录成功' };
    }

    /** 通道没开/凭证没配 → 503; 目标格式不对 → 400。两个验证码端点共用。 */
    private requireUsableTarget(channel: VerificationChannel, raw: string): string {
        if (!this.verificationService.channelAvailable(channel)) {
            throw new ServiceUnavailableException(
                channel === 'sms' ? '短信验证码通道未启用' : '邮箱验证码通道未启用',
            );
        }
        const target = normalizeTarget(channel, raw);
        if (!target) {
            throw new BadRequestException(
                channel === 'sms' ? '手机号格式不正确' : '邮箱格式不正确',
            );
        }
        return target;
    }

    private setAuthCookies(response: Response, tokens: Record<string, string>): void {
        response.cookie(CookieNames.AUTH_TOKEN, tokens[CookieNames.AUTH_TOKEN], {
            httpOnly: false,
            secure: false,
            sameSite: 'lax',
        });
        response.cookie(CookieNames.REFRESH_TOKEN, tokens[CookieNames.REFRESH_TOKEN], {
            httpOnly: true,
            secure: false,
            sameSite: 'lax',
            maxAge: 30 * 24 * 60 * 60 * 1000,
        });
    }

    private handleAuthRedirect(
        @Req() request: Request,
        @Res() response: Response,
    ): void {
        const user = request.user;
        const token = this.authService.login(user as UserEntity);
        const state = request.query.state;

        if (state === 'cli') {
            response.redirect(
                `http://localhost:8000/cli/callback?${CookieNames.AUTH_TOKEN}=${token[CookieNames.AUTH_TOKEN]}&${CookieNames.REFRESH_TOKEN}=${token[CookieNames.REFRESH_TOKEN]}`,
            );
            return;
        }

        if (typeof state === 'string' && state.startsWith('cli-port-')) {
            const portString = state.replace('cli-port-', '');
            const port = Number.parseInt(portString, 10);
            if (!Number.isNaN(port) && port >= 1 && port <= 65_535) {
                response.redirect(
                    `http://localhost:${String(port)}/cli/callback?${CookieNames.AUTH_TOKEN}=${token[CookieNames.AUTH_TOKEN]}&${CookieNames.REFRESH_TOKEN}=${token[CookieNames.REFRESH_TOKEN]}`,
                );
                return;
            }
        }

        if (state === 'cli-no-redirect') {
            const authToken = token[CookieNames.AUTH_TOKEN];
            const refreshToken = token[CookieNames.REFRESH_TOKEN];
            response.status(200).send(`
        <html>
        <head>
            <title>认证成功</title>
            <style>
                body { font-family: Arial, sans-serif; padding: 40px; line-height: 1.6; }
                .token { background-color: #f4f4f4; padding: 10px; border: 1px solid #ddd; word-wrap: break-word; }
                button { cursor: pointer; margin: 10px 0; padding: 10px 20px; background-color: #4CAF50; color: white; border: none; border-radius: 4px; }
                button:hover { background-color: #45a049; }
                h1 { color: #4CAF50; }
                h2 { color: #333; }
            </style>
        </head>
        <body>
            <h1>认证成功</h1>
            <p>请从下方复制您的令牌并粘贴回应用程序。</p>

            <h2>认证令牌</h2>
            <div class="token" id="authToken">${authToken}</div>
            <button onclick="copyToClipboard('authToken')">复制认证令牌</button>

            <h2>刷新令牌</h2>
            <div class="token" id="refreshToken">${refreshToken}</div>
            <button onclick="copyToClipboard('refreshToken')">复制刷新令牌</button>

            <script>
                function copyToClipboard(elementId) {
                    var copyText = document.getElementById(elementId);
                    var textArea = document.createElement('textarea');
                    textArea.value = copyText.textContent;
                    document.body.appendChild(textArea);
                    textArea.select();
                    document.execCommand('Copy');
                    textArea.remove();
                }
            </script>
        </body>
        </html>
            `);
            return;
        }

        response.cookie(CookieNames.AUTH_TOKEN, token[CookieNames.AUTH_TOKEN], {
            httpOnly: false,
            secure: false,
            sameSite: 'lax',
        });
        response.cookie(
            CookieNames.REFRESH_TOKEN,
            token[CookieNames.REFRESH_TOKEN],
            {
                httpOnly: true,
                secure: false,
                sameSite: 'lax',
                maxAge: 30 * 24 * 60 * 60 * 1000,
            },
        );
        // 根据请求 Host 动态确定前端地址，兼容远程 IP/域名访问
        const host = request.get('host') || `localhost:${env.FRONTEND_URL?.split(':').pop() || '8003'}`;
        const proto = request.get('x-forwarded-proto') || 'http';
        const frontendBase = `${proto}://${host}`;
        response.redirect(`${frontendBase}/landing`);
    }

    @Get('validate-token')
    @UserOnly()
    @OutputDto(null) // TODO: type API response
    async validateToken(
        @Req() request: Request,
        @Res() response: Response,
    ): Promise<void> {
        // 子应用身份转发: nginx auth_request 把这里的响应头通过 auth_request_set
        // 传给 /egodata/api/。名字可能是中文, 头里只能用 ASCII, 故 URL 编码。
        const auth = (
            request as unknown as { user?: { user?: { uuid?: string } } }
        ).user;
        try {
            const user = await this.userService.findOneByUUID(
                auth?.user?.uuid ?? '',
                { uuid: true, role: true, name: true, email: true },
                {},
            );
            response.setHeader('X-MC-User-Id', user.uuid);
            response.setHeader(
                'X-MC-User-Name',
                encodeURIComponent(user.name ?? ''),
            );
            response.setHeader(
                'X-MC-User-Email',
                encodeURIComponent(user.email ?? ''),
            );
            response.setHeader('X-MC-User-Role', user.role ?? 'USER');
        } catch {
            response.status(401).json({ message: '无效的令牌' });
            return;
        }
        response.status(200).json({ message: '令牌有效' });
    }

    @Post('refresh-token')
    @OutputDto(null) // TODO: type API response
    async refreshToken(@Req() request: Request, @Res() response: Response) {
        // eslint-disable-next-line @typescript-eslint/no-unsafe-assignment
        const refreshToken = request.cookies[CookieNames.REFRESH_TOKEN];
        if (!refreshToken) {
            return response
                .status(401)
                .json({ message: '未找到刷新令牌' });
        }

        try {
            // eslint-disable-next-line @typescript-eslint/no-unsafe-assignment, @typescript-eslint/no-unsafe-argument
            const payload = this.jwtService.verify(refreshToken);

            // @ts-ignore

            // eslint-disable-next-line @typescript-eslint/no-unsafe-argument, @typescript-eslint/no-unsafe-member-access
            const user = await this.userService.findOneByUUID(payload.uuid, {
                uuid: true,
                email: true,
                role: true,
            });

            // eslint-disable-next-line @typescript-eslint/no-unnecessary-condition
            if (!user) {
                return response
                    .status(401)
                    .json({ message: '无效的刷新令牌' });
            }

            const newAuthToken = this.jwtService.sign(
                { uuid: user.uuid },
                { expiresIn: '30m' },
            );
            response.cookie(CookieNames.AUTH_TOKEN, newAuthToken, {
                httpOnly: false,
                secure: false,
                sameSite: 'strict',
            });
            return response.status(200).json({ message: '令牌已刷新' });
        } catch {
            throw InvalidJwtTokenException;
        }
    }

    @Post('logout')
    @OutputDto(null) // TODO: type API response
    logout(@Res() response: Response): void {
        response.cookie(CookieNames.AUTH_TOKEN, '', {
            httpOnly: false,
            expires: new Date(0),
            secure: true,
        });
        response.cookie(CookieNames.REFRESH_TOKEN, '', {
            httpOnly: true,
            expires: new Date(0),
            secure: true,
        });
        response.status(200).json({ message: '已退出登录' });
    }
}

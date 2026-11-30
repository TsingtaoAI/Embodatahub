import { AuthFlowException } from '@/types/auth-flow-exception';
import type { VerificationChannel } from '@rslstudio/api-dto';
import { AffiliationGroupService } from '@rslstudio/backend-common';
import { AccountEntity } from '@rslstudio/backend-common/entities/auth/account.entity';
import { UserEntity } from '@rslstudio/backend-common/entities/user/user.entity';
import {
    AccessGroupConfig,
    CookieNames,
    Providers,
    UserRole,
} from '@rslstudio/shared';
import { ConflictException, Injectable, OnModuleInit } from '@nestjs/common';
import { ConfigService } from '@nestjs/config';
import { JwtService } from '@nestjs/jwt';
import { InjectRepository } from '@nestjs/typeorm';
import { JwtPayload } from 'jsonwebtoken';
import { Repository } from 'typeorm';
import { LocalAuthService } from '../endpoints/auth/local.strategy';
import logger from '../logger';

@Injectable()
export class AuthService implements OnModuleInit {
    private readonly config: AccessGroupConfig;

    constructor(
        private jwtService: JwtService,
        @InjectRepository(AccountEntity)
        private accountRepository: Repository<AccountEntity>,
        @InjectRepository(UserEntity)
        private userRepository: Repository<UserEntity>,
        private affiliationGroupService: AffiliationGroupService,
        private configService: ConfigService,
        private localAuthService: LocalAuthService,
    ) {
        // eslint-disable-next-line @typescript-eslint/no-unsafe-assignment
        const config = this.configService.get('accessConfig');
        if (config === undefined) throw new Error('Access config not found');
        // eslint-disable-next-line @typescript-eslint/no-unsafe-assignment
        this.config = config;
    }

    async onModuleInit(): Promise<void> {
        await this.affiliationGroupService.createAccessGroups(this.config);
    }

    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    async validateAndCreateUserByGitHub(profile: any): Promise<UserEntity> {
        // eslint-disable-next-line @typescript-eslint/no-unsafe-assignment
        const { id, emails, displayName, photos } = profile;

        // eslint-disable-next-line @typescript-eslint/no-unsafe-assignment, @typescript-eslint/no-unsafe-member-access
        const email = emails[0].value;

        const account = await this.accountRepository.findOne({
            // eslint-disable-next-line @typescript-eslint/no-unsafe-assignment
            where: { oauthID: id, provider: Providers.GITHUB },
            relations: ['user'],
        });

        if (account !== null && account.user === undefined) {
            logger.error('账户存在但未关联用户！');
            throw new AuthFlowException(
                '账户存在但未关联用户！',
            );
        }

        if (account?.user !== undefined) {
            return account.user;
        }

        return this.create(
            // eslint-disable-next-line @typescript-eslint/no-unsafe-argument
            id,
            Providers.GITHUB,
            // eslint-disable-next-line @typescript-eslint/no-unsafe-argument
            email,
            // eslint-disable-next-line @typescript-eslint/no-unsafe-argument
            displayName,

            // eslint-disable-next-line @typescript-eslint/no-unsafe-argument, @typescript-eslint/no-unsafe-member-access
            photos[0].value,
        );
    }

    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    async validateAndCreateUserByFakeOAuth(profile: any): Promise<UserEntity> {
        // eslint-disable-next-line @typescript-eslint/no-unsafe-assignment
        const { id, email, displayName, photo } = profile;

        const account = await this.accountRepository.findOne({
            // eslint-disable-next-line @typescript-eslint/no-unsafe-assignment
            where: { oauthID: id, provider: Providers.FakeOAuth },
            relations: ['user'],
        });

        if (account !== null && account.user === undefined) {
            logger.error('账户存在但未关联用户！');
            throw new AuthFlowException(
                '账户存在但未关联用户！',
            );
        }

        if (account?.user !== undefined) {
            return account.user;
        }

        // eslint-disable-next-line @typescript-eslint/no-unsafe-argument
        return this.create(id, Providers.FakeOAuth, email, displayName, photo);
    }

    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    async validateAndCreateUserByGoogle(profile: any): Promise<UserEntity> {
        // eslint-disable-next-line @typescript-eslint/no-unsafe-assignment
        const { id, emails, displayName, photos } = profile;

        // eslint-disable-next-line @typescript-eslint/no-unsafe-assignment, @typescript-eslint/no-unsafe-member-access
        const email = emails[0].value;

        const account = await this.accountRepository.findOne({
            // eslint-disable-next-line @typescript-eslint/no-unsafe-assignment
            where: { oauthID: id, provider: Providers.GOOGLE },
            relations: ['user'],
        });

        if (account !== null && account.user === undefined) {
            logger.error('账户存在但未关联用户！');
            throw new AuthFlowException(
                '账户存在但未关联用户！',
            );
        }

        if (account?.user !== undefined) {
            return account.user;
        }

        return this.create(
            // eslint-disable-next-line @typescript-eslint/no-unsafe-argument
            id,
            Providers.GOOGLE,
            // eslint-disable-next-line @typescript-eslint/no-unsafe-argument
            email,
            // eslint-disable-next-line @typescript-eslint/no-unsafe-argument
            displayName,

            // eslint-disable-next-line @typescript-eslint/no-unsafe-argument, @typescript-eslint/no-unsafe-member-access
            photos[0].value,
        );
    }

    login(user: UserEntity) {
        const payload: JwtPayload = {
            uuid: user.uuid,
        };
        return {
            [CookieNames.AUTH_TOKEN]: this.jwtService.sign(payload, {
                expiresIn: '30m',
            }),
            [CookieNames.REFRESH_TOKEN]: this.jwtService.sign(payload, {
                expiresIn: '7d',
            }),
        };
    }

    /**
     * Create a new account and user with the given information.
     *
     * If the user already exists, but has no linked account, the account will be linked to the existing user.
     * If the user exists and has a linked account, this method throws an error.
     *
     * @param oauthID The ID provided by the OAuth provider
     * @param provider The OAuth provider (e.g. 'google')
     * @param email The email address of the user
     * @param username The name of the user
     * @param picture The URL of the user's profile picture
     */
    async create(
        oauthID: string,
        provider: Providers,
        email: string,
        username: string,
        picture: string,
    ): Promise<UserEntity> {
        return createNewUser(
            this.config,
            this.userRepository,
            this.accountRepository,
            this.affiliationGroupService,
            {
                oauthID,
                provider,
                email,
                username,
                picture,
            },
        );
    }

    /**
     * Register a new user with email and password (local authentication).
     *
     * Unlike OAuth users, local users do not have an AccountEntity record.
     * The password is hashed before storage.
     *
     * @param name The display name of the user
     * @param email The email address (must be unique)
     * @param password The plain-text password (will be hashed)
     * @param phone Optional phone number, already normalized to E.164 by the controller
     * @returns The created user entity (without password)
     * @throws AuthFlowException if the email is already registered
     */
    async registerLocal(
        name: string,
        email: string,
        password: string,
        phone?: string,
    ): Promise<UserEntity> {
        // Check for existing user (including OAuth-only users)
        const existingUser = await this.userRepository.findOne({
            where: { email },
            relations: ['account'],
        });

        if (existingUser) {
            throw new ConflictException('该邮箱已被注册');
        }

        // 手机号是选填的, 所以这步必须**有值才查**: TypeORM 会把 undefined 的 where
        // 条件丢掉, findOne({where:{phone:undefined}}) 退化成「随便返回第一个用户」,
        // 那样所有人注册都会被误判成手机号已占用。
        if (phone) {
            const phoneTaken = await this.userRepository.findOne({
                where: { phone },
            });
            if (phoneTaken) {
                throw new ConflictException('该手机号已被注册');
            }
        }

        // Hash the password
        const hashedPassword = await this.localAuthService.hashPassword(password);

        return await this.createLocalUser({
            name,
            email,
            phone,
            password: hashedPassword,
        });
    }

    /**
     * Register a user who proved themselves with a verification code.
     *
     * The `target` is already normalized by VerificationService: a phone number in E.164
     * form, or a lower-cased email. A phone signup may leave the email out entirely, which
     * is why `UserEntity.email` is nullable.
     *
     * @throws ConflictException if the phone/email already has an account
     */
    async registerWithCode(params: {
        name: string;
        channel: VerificationChannel;
        target: string;
        password?: string;
        email?: string;
    }): Promise<UserEntity> {
        const { name, channel, target } = params;
        // 手机号那条路必须按 phone 查。拿 `target` 去查 email 是不行的: TypeORM 会把
        // undefined 的 where 条件**丢掉**, 于是 findOne({where:{email:undefined}})
        // 退化成「随便返回第一个用户」。
        const existing =
            channel === 'sms'
                ? await this.userRepository.findOne({
                      where: { phone: target },
                      relations: ['account'],
                  })
                : await this.userRepository.findOne({
                      where: { email: target },
                      relations: ['account'],
                  });
        if (existing) {
            throw new ConflictException(
                channel === 'sms' ? '该手机号已被注册' : '该邮箱已被注册',
            );
        }

        const password = params.password
            ? await this.localAuthService.hashPassword(params.password)
            : undefined;

        return await this.createLocalUser(
            channel === 'sms'
                ? { name, phone: target, email: params.email, password }
                : { name, email: target, password, emailVerifiedAt: new Date() },
        );
    }

    /**
     * 按验证码通道的规范目标找用户; 找不到返回 null。
     *
     * 同样地, 手机号只按 phone 查 —— 绝不能让一个空的 email 走进 where。
     */
    async findUserByTarget(
        channel: VerificationChannel,
        target: string,
    ): Promise<UserEntity | null> {
        return await this.userRepository.findOne({
            where: channel === 'sms' ? { phone: target } : { email: target },
            select: ['uuid', 'email', 'name', 'role', 'avatarUrl', 'emailVerifiedAt'],
        });
    }

    /**
     * 记下「这个邮箱什么时候被证明过」。已记过就不动 —— 首次验证的时间更有意义。
     * 这是审计记录, 不是登入门槛: 验证码只发到那个邮箱, 拿到码本身就是证明。
     */
    async markEmailVerified(user: UserEntity): Promise<void> {
        if (user.emailVerifiedAt || !user.uuid) {
            return;
        }
        await this.userRepository.update({ uuid: user.uuid }, { emailVerifiedAt: new Date() });
    }

    /**
     * 建档收尾: 存 user → 建主群组 → 按邮箱挂附属组。邮箱可空(手机号注册就是空的)——
     * 附属组那步用的是 `user.email?.endsWith(...)`, 空邮箱只是不进任何组, 不会炸。
     */
    private async createLocalUser(profile: {
        name: string;
        email?: string;
        phone?: string;
        password?: string;
        emailVerifiedAt?: Date;
    }): Promise<UserEntity> {
        let user: UserEntity = this.userRepository.create({
            name: profile.name,
            email: profile.email,
            phone: profile.phone,
            password: profile.password,
            emailVerifiedAt: profile.emailVerifiedAt ?? null,
            role: UserRole.USER,
            avatarUrl: '',
        });

        user = await this.userRepository.save(user);
        user = await this.userRepository.findOneOrFail({
            where: { uuid: user.uuid },
            relations: ['memberships'],
            select: ['uuid', 'name', 'email', 'role', 'avatarUrl'],
        });

        // Create and Link Access Groups
        await this.affiliationGroupService.createPrimaryGroup(user);
        await this.affiliationGroupService.addToAffiliationGroups(
            this.config,
            user,
        );

        return await this.userRepository.findOneOrFail({
            where: { uuid: user.uuid },
            relations: ['memberships'],
            select: ['uuid', 'name', 'email', 'role', 'avatarUrl'],
        });
    }
}

/**
 * Create access groups from the access group config.
 *
 * @param config
 * @param userRepository
 * @param accountRepository
 * @param affiliationGroupService
 * @param options
 */
export const createNewUser = async (
    config: AccessGroupConfig,
    userRepository: Repository<UserEntity>,
    accountRepository: Repository<AccountEntity>,
    affiliationGroupService: AffiliationGroupService,
    options: {
        oauthID: string;
        provider: Providers;
        email: string;
        username: string;
        picture: string;
    },
): Promise<UserEntity> => {
    const existingUser = await userRepository.findOne({
        where: { email: options.email },
        relations: ['account'],
    });

    // assert that we don't have a user with the same email but a different provider
    if (!!existingUser && existingUser.account) {
        throw new AuthFlowException(
            '用户已存在且已关联账户！请使用其他 OAuth 提供商。',
        );
    }

    const account: AccountEntity = accountRepository.create({
        oauthID: options.oauthID,
        provider: options.provider,
    });

    // if the user exists but has no linked account
    if (!!existingUser && !existingUser.account) {
        logger.info(
            `Linking account ${account.uuid} to existing user ${existingUser.uuid}`,
        );
        account.user = existingUser;
        return accountRepository.save(account).then(() => existingUser);
    }

    /////////////////////////////////////////////////////////
    // Create New User and Link Account
    /////////////////////////////////////////////////////////

    logger.debug(`Creating new user with email ${options.email}`);

    let user: UserEntity = userRepository.create({
        email: options.email,
        name: options.username,
        role: UserRole.USER,
        avatarUrl: options.picture || '',
    });

    user.account = await accountRepository.save(account);
    user = await userRepository.save(user);
    user = await userRepository.findOneOrFail({
        where: { uuid: user.uuid },
        relations: ['memberships'],
        select: ['uuid', 'name', 'email', 'role', 'avatarUrl'],
    });

    /////////////////////////////////////////////////////////
    // Create and Link Access Groups
    /////////////////////////////////////////////////////////

    await affiliationGroupService.createPrimaryGroup(user);

    await affiliationGroupService.addToAffiliationGroups(config, user);

    return await userRepository.findOneOrFail({
        where: { uuid: user.uuid },
        relations: ['memberships'],
        select: ['uuid', 'name', 'email', 'role', 'avatarUrl'],
    });
};

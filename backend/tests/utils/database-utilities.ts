import {
    AccessGroupEntity,
    AccountEntity,
    AffiliationGroupService,
    ALL_ENTITIES,
    GroupMembershipEntity,
    UserEntity,
} from '@rslstudio/backend-common';
import { Providers, UserRole } from '@rslstudio/shared';
import jwt from 'jsonwebtoken';
import * as crypto from 'node:crypto';
import * as fs from 'node:fs';

import { createNewUser } from '@/services/auth.service';
import path from 'node:path';
import process from 'node:process';
import { DataSource } from 'typeorm';

const databasePort = process.env.DB_PORT;

/**
 * 破坏性测试助手只允许跑在测试库上。
 *
 * 背景: jest 配置用 dotenv 读的是仓库根 `.env`, 也就是**生产配置**; 而这里直接用
 * `process.env.DB_DATABASE`。于是「本地跑一遍全量测试」= 把整套生产表 TRUNCATE 掉
 * —— 2026-09-27 真发生过一次。
 */
const TEST_DB_NAME_PATTERN = /(test|e2e|scratch)/i;

function assertTestDatabase(operation: string): void {
    const name = process.env.DB_DATABASE ?? '';
    if (!TEST_DB_NAME_PATTERN.test(name)) {
        throw new Error(
            `[database-utilities] 拒绝对数据库 "${name}" 执行 ${operation}: ` +
                '它看起来不是测试库。破坏性测试助手只允许跑在一次性库上, ' +
                '请把 DB_DATABASE 指向名字里含 test/e2e/scratch 的库(如 rslstudio_settings_e2e)。',
        );
    }
}

export const database = new DataSource({
    type: 'postgres',
    host: 'localhost',
    port: Number.parseInt(databasePort ?? '5432', 10),
    ssl: process.env.DB_SSL === 'true',
    username: process.env.DB_USER ?? '',
    password: process.env.DB_PASSWORD ?? '',
    database: process.env.DB_DATABASE ?? '',
    synchronize: false,
    entities: ALL_ENTITIES,
});

export const clearAllData = async () => {
    assertTestDatabase('TRUNCATE 全表的 clearAllData()');

    let retries = 3;
    while (retries > 0) {
        try {
            const entities = database.entityMetadatas;

            // filter out the tables that should not be cleared (e.g. views)
            const tablesToClear = entities
                // eslint-disable-next-line @typescript-eslint/no-unnecessary-condition
                .filter((entity) => entity.tableName !== undefined)
                .filter((entity) => !entity.tableName.includes('view'))
                .filter((entity) => !entity.tableName.includes('materialized'))
                .map((entity) => `"${entity.tableName}"`)
                .join(', ');

            await database.query(`TRUNCATE ${tablesToClear} CASCADE;`);
            return;
        } catch (error: unknown) {
            retries--;
            if (retries === 0) {
                const message =
                    error instanceof Error ? error.message : String(error);
                throw new Error(`ERROR: Cleaning test database: ${message}`);
            }
            // Wait for a short time before retrying
            await new Promise((resolve) => setTimeout(resolve, 50));
        }
    }
};

export const mockDatabaseUser = async (
    email: string,
    username = 'Test User',
    role: UserRole = UserRole.USER,
): Promise<string> => {
    assertTestDatabase('创建测试用户的 mockDatabaseUser()');

    // read config from access_config.json

    const configPath = path.join(__dirname, '../../src/access_config.json');
    // eslint-disable-next-line @typescript-eslint/no-unsafe-assignment
    const config = JSON.parse(fs.readFileSync(configPath, 'utf8'));
    const accessGroupRepository = database.getRepository(AccessGroupEntity);
    const groupMembershipRepository = database.getRepository(
        GroupMembershipEntity,
    );
    const affiliationGroupService = new AffiliationGroupService(
        accessGroupRepository,
        groupMembershipRepository,
    );
    // eslint-disable-next-line @typescript-eslint/no-unsafe-argument
    await affiliationGroupService.createAccessGroups(config);

    const userRepository = database.getRepository(UserEntity);
    const accountRepository = database.getRepository(AccountEntity);

    // hash the email to create a unique oauthID
    const hash = crypto.createHash('sha256');
    hash.update(email);
    const oauthID = hash.digest('hex');

    await createNewUser(
        // eslint-disable-next-line @typescript-eslint/no-unsafe-argument
        config,
        userRepository,
        accountRepository,
        affiliationGroupService,
        {
            oauthID,
            provider: Providers.GOOGLE,
            email: email,
            username: username,
            picture: 'https://example.com/picture.jpg',
        },
    );

    // eslint-disable-next-line @typescript-eslint/no-unnecessary-condition
    if (role) {
        const user = await userRepository.findOneOrFail({
            where: { email: email },
        });

        user.role = role;
        await userRepository.save(user);
    }

    const user = await userRepository.findOneOrFail({
        where: { email: email },
    });
    return user.uuid;
};

export const getJwtToken = (user: UserEntity): string => {
    const jwtSecret = process.env.JWT_SECRET;
    if (!jwtSecret) {
        throw new Error(
            'JWT_SECRET is not defined in the environment variables.',
        );
    }
    return jwt.sign({ uuid: user.uuid }, jwtSecret);
};

export const getUserFromDatabase = async (uuid: string) => {
    const userRepository = database.getRepository(UserEntity);
    return await userRepository.findOneOrFail({
        where: { uuid: uuid },
    });
};

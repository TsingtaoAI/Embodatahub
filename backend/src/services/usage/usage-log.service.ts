import { UsageEventEntity } from '@rslstudio/backend-common/entities/usage/usage-event.entity';
import { Injectable, OnModuleDestroy } from '@nestjs/common';
import { Cron, CronExpression } from '@nestjs/schedule';
import { InjectRepository } from '@nestjs/typeorm';
import { LessThan, Repository } from 'typeorm';
import logger from '../../logger';
import {
    UsageEventDto,
    UsageEventsDto,
    UsageModuleCountDto,
    UsageQueryDto,
    UsageStatsDto,
    UsageUserCountDto,
} from '@rslstudio/api-dto';
import { resolveModule } from './usage-modules';

/** 日志只留 90 天(用户 2026-09-29 定的), 靠每小时的 @Cron 清, 不依赖外部脚本。 */
export const USAGE_RETENTION_DAYS = 90;

/** 攒够这么多条立刻落库, 否则最多等这么久 —— 写日志不该给请求加同步延迟。 */
const MAX_BUFFER = 200;
const FLUSH_INTERVAL_MS = 2000;

const STATS_TOP_N = 20;

export interface UsageEventInput {
    userUuid?: string | null;
    userName?: string | null;
    userRole?: string | null;
    source: string;
    /** 原始路径, 模块名由这里解析 —— 调用方不必自己判断模块。 */
    path: string;
    method?: string | null;
    statusCode?: number | null;
    durationMs?: number | null;
}

/**
 * 使用记录的写入与查询。
 *
 * 写入路径**绝不抛错**: 日志是旁路, 不能因为记录失败把一个正常请求带崩。落库失败只打
 * 日志并丢弃这一批(宁可丢日志, 也不要无界增长的内存缓冲)。
 */
@Injectable()
export class UsageLogService implements OnModuleDestroy {
    private buffer: Record<string, unknown>[] = [];
    private flushTimer?: NodeJS.Timeout;

    constructor(
        @InjectRepository(UsageEventEntity)
        private readonly repo: Repository<UsageEventEntity>,
    ) {}

    record(event: UsageEventInput): void {
        try {
            this.buffer.push({
                userUuid: event.userUuid ?? null,
                userName: event.userName ?? null,
                userRole: event.userRole ?? null,
                source: event.source,
                module: resolveModule(event.path),
                target: this.buildTarget(event),
                method: event.method ?? null,
                statusCode: event.statusCode ?? null,
                durationMs: event.durationMs ?? null,
            });

            if (this.buffer.length >= MAX_BUFFER) void this.flush();
            else this.scheduleFlush();
        } catch (error: unknown) {
            logger.error('使用记录入队失败', error);
        }
    }

    /** page 只存路由; action 存 `METHOD /url`, 且 URL 里的 query 只留路由相关部分。 */
    private buildTarget(event: UsageEventInput): string {
        if (event.method === undefined || event.method === null) {
            return event.path.slice(0, 512);
        }
        return `${event.method} ${event.path}`.slice(0, 512);
    }

    private scheduleFlush(): void {
        if (this.flushTimer !== undefined) return;

        this.flushTimer = setTimeout(() => {
            this.flushTimer = undefined;
            void this.flush();
        }, FLUSH_INTERVAL_MS);

        // 别为了一个 2 秒的定时器把进程钉住不退出
        this.flushTimer.unref();
    }

    async flush(): Promise<void> {
        if (this.flushTimer !== undefined) {
            clearTimeout(this.flushTimer);
            this.flushTimer = undefined;
        }

        const batch = this.buffer.splice(0, this.buffer.length);
        if (batch.length === 0) return;

        try {
            await this.repo.insert(batch);
        } catch (error: unknown) {
            logger.error(
                `使用记录写入失败, 丢弃 ${batch.length.toString()} 条`,
                error,
            );
        }
    }

    /** 退出前把缓冲里剩下的落掉, 否则最后几秒的事件会随进程一起消失。 */
    async onModuleDestroy(): Promise<void> {
        await this.flush();
    }

    async sweepRetention(): Promise<number> {
        try {
            const cutoff = new Date(
                Date.now() - USAGE_RETENTION_DAYS * 24 * 60 * 60 * 1000,
            );
            const result = await this.repo.delete({ createdAt: LessThan(cutoff) });
            return result.affected ?? 0;
        } catch (error: unknown) {
            logger.error('使用记录清理失败', error);
            return 0;
        }
    }

    @Cron(CronExpression.EVERY_HOUR)
    async handleRetentionCron(): Promise<void> {
        const deleted = await this.sweepRetention();
        if (deleted > 0) {
            logger.debug(
                `使用记录清理: 删除 ${deleted.toString()} 条(超过 ${USAGE_RETENTION_DAYS.toString()} 天)`,
            );
        }
    }

    /** 管理员看的日志表。显式挑字段 —— DTO 校验开着 forbidNonWhitelisted, 多余字段会 500。 */
    async findEvents(query: UsageQueryDto): Promise<UsageEventsDto> {
        const qb = this.repo.createQueryBuilder('event');

        if (query.userUuid !== undefined) {
            qb.andWhere('event.userUuid = :userUuid', {
                userUuid: query.userUuid,
            });
        }
        if (query.module !== undefined) {
            qb.andWhere('event.module = :module', { module: query.module });
        }
        if (query.source !== undefined) {
            qb.andWhere('event.source = :source', { source: query.source });
        }
        if (query.from !== undefined) {
            qb.andWhere('event.createdAt >= :from', { from: query.from });
        }
        if (query.to !== undefined) {
            qb.andWhere('event.createdAt <= :to', { to: query.to });
        }

        qb.orderBy('event.createdAt', 'DESC')
            .skip(query.skip)
            .take(query.take);

        const [rows, count] = await qb.getManyAndCount();

        return {
            data: rows.map((row) => this.toDto(row)),
            count,
            skip: query.skip,
            take: query.take,
        };
    }

    private toDto(row: UsageEventEntity): UsageEventDto {
        return {
            uuid: row.uuid,
            createdAt: row.createdAt,
            userUuid: row.userUuid ?? null,
            userName: row.userName ?? null,
            userRole: row.userRole ?? null,
            source: row.source === 'action' ? 'action' : 'page',
            module: row.module,
            target: row.target,
            method: row.method ?? null,
            statusCode: row.statusCode ?? null,
            durationMs: row.durationMs ?? null,
        };
    }

    async stats(days: number): Promise<UsageStatsDto> {
        const since = new Date(Date.now() - days * 24 * 60 * 60 * 1000);

        // 单独查总数: 下面两张榜都只取前 N 名, 拿它们相加会少算。
        const totalRow = await this.repo
            .createQueryBuilder('event')
            .select('COUNT(*)', 'count')
            .where('event.createdAt >= :since', { since })
            .getRawOne<{ count: string }>();

        const moduleRows = await this.repo
            .createQueryBuilder('event')
            .select('event.module', 'module')
            .addSelect('COUNT(*)', 'count')
            .where('event.createdAt >= :since', { since })
            .groupBy('event.module')
            .orderBy('COUNT(*)', 'DESC')
            .limit(STATS_TOP_N)
            .getRawMany<{ module: string; count: string }>();

        const userRows = await this.repo
            .createQueryBuilder('event')
            .select('event.userUuid', 'userUuid')
            .addSelect('event.userName', 'userName')
            .addSelect('COUNT(*)', 'count')
            .where('event.createdAt >= :since', { since })
            .groupBy('event.userUuid')
            .addGroupBy('event.userName')
            .orderBy('COUNT(*)', 'DESC')
            .limit(STATS_TOP_N)
            .getRawMany<{
                userUuid: string | null;
                userName: string | null;
                count: string;
            }>();

        const modules: UsageModuleCountDto[] = moduleRows.map((row) => ({
            module: row.module,
            count: Number(row.count),
        }));

        const users: UsageUserCountDto[] = userRows.map((row) => ({
            userUuid: row.userUuid,
            userName: row.userName,
            count: Number(row.count),
        }));

        return {
            days,
            total: Number(totalRow?.count ?? 0),
            modules,
            users,
        };
    }
}

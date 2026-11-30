import { Column, CreateDateColumn, Entity, Index } from 'typeorm';

/**
 * 用户使用记录。
 *
 * 两条来源(见 `backend/src/services/usage/`):
 * - `source === 'page'`   前端路由 beacon, 每个页面浏览一条 —— 回答"谁看了哪个模块"
 * - `source === 'action'` 后端中间件, 只记写操作(POST/PUT/PATCH/DELETE) —— 回答"谁动了什么"
 *
 * 刻意**不落请求体/响应体**(避免密码、token 进日志), 也**不给 user 建外键**:
 * 用户被删后日志仍要可读, 身份靠 `userName`/`userRole` 快照。
 */
@Entity({ name: 'usage_event' })
export class UsageEventEntity {
    @Column({ primary: true, generated: 'uuid' })
    uuid!: string;

    @Index()
    @CreateDateColumn({
        type: 'timestamptz',
        default: () => 'CURRENT_TIMESTAMP',
    })
    createdAt!: Date;

    /** 事件发生时的用户身份快照 —— 改名/改角色/删号都不影响历史可读性。 */
    @Index()
    @Column({ type: 'varchar', nullable: true })
    userUuid?: string | null;

    @Column({ type: 'varchar', nullable: true })
    userName?: string | null;

    @Column({ type: 'varchar', nullable: true })
    userRole?: string | null;

    /** `'page'` | `'action'`。用 varchar 而非 enum: 将来加来源不必 ALTER TYPE。 */
    @Column({ type: 'varchar', length: 16 })
    source!: string;

    /** 业务模块 id, 由路径前缀解析(见 `services/usage/usage-modules.ts`)。 */
    @Index()
    @Column({ type: 'varchar', length: 64 })
    module!: string;

    /** page = 路由 path; action = `METHOD /原始URL`(query 只保留白名单键)。 */
    @Column({ type: 'varchar', length: 512 })
    target!: string;

    @Column({ type: 'varchar', length: 10, nullable: true })
    method?: string | null;

    @Column({ type: 'int', nullable: true })
    statusCode?: number | null;

    @Column({ type: 'int', nullable: true })
    durationMs?: number | null;

    @Column({ type: 'jsonb', nullable: true })
    meta?: Record<string, unknown> | null;
}

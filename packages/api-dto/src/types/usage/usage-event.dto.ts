/**
 * 「使用记录」的读取契约。
 *
 * 与 `settings-group.dto.ts` 同一个理由用 class + 老老实实加校验装饰器: 全局
 * `GlobalResponseValidationInterceptor` 开着 `forbidNonWhitelisted`, 往响应里多塞一个字段
 * 会当场变成 500 —— 对一张记录用户行为的表来说, 这个兜底能保证不会顺手把请求体之类
 * 不该露的东西带出去。
 */

import { PaginatedQueryDto } from '@api-dto/pagination';
import { ApiProperty } from '@nestjs/swagger';
import { Type } from 'class-transformer';
import {
    IsDate,
    IsIn,
    IsInt,
    IsNumber,
    IsOptional,
    IsString,
    IsUUID,
    ValidateNested,
} from 'class-validator';

export const USAGE_SOURCES = ['page', 'action'] as const;
export type UsageSource = (typeof USAGE_SOURCES)[number];

export class UsageEventDto {
    @ApiProperty()
    @IsUUID()
    uuid!: string;

    @ApiProperty()
    @IsDate()
    createdAt!: Date;

    @ApiProperty({ nullable: true })
    @IsOptional()
    @IsUUID()
    userUuid?: string | null;

    /** 事件发生时的快照 —— 用户改名/删号后这里仍是当时的值。 */
    @ApiProperty({ nullable: true })
    @IsOptional()
    @IsString()
    userName?: string | null;

    @ApiProperty({ nullable: true })
    @IsOptional()
    @IsString()
    userRole?: string | null;

    @ApiProperty({ enum: USAGE_SOURCES })
    @IsIn(USAGE_SOURCES)
    source!: UsageSource;

    @ApiProperty({ example: 'project' })
    @IsString()
    module!: string;

    @ApiProperty({ example: '/projects' })
    @IsString()
    target!: string;

    @ApiProperty({ nullable: true })
    @IsOptional()
    @IsString()
    method?: string | null;

    @ApiProperty({ nullable: true })
    @IsOptional()
    @IsInt()
    statusCode?: number | null;

    @ApiProperty({ nullable: true })
    @IsOptional()
    @IsInt()
    durationMs?: number | null;
}

export class UsageEventsDto {
    @ApiProperty({ type: [UsageEventDto] })
    @ValidateNested({ each: true })
    @Type(() => UsageEventDto)
    data!: UsageEventDto[];

    @ApiProperty()
    @IsNumber()
    count!: number;

    @ApiProperty()
    @IsNumber()
    skip!: number;

    @ApiProperty()
    @IsNumber()
    take!: number;
}

export class UsageQueryDto extends PaginatedQueryDto {
    @IsOptional()
    @IsUUID()
    @ApiProperty({ required: false, description: '只看某个用户' })
    userUuid?: string;

    @IsOptional()
    @IsString()
    @ApiProperty({ required: false, example: 'project', description: '只看某个模块' })
    module?: string;

    @IsOptional()
    @IsIn(USAGE_SOURCES)
    @ApiProperty({ required: false, enum: USAGE_SOURCES })
    source?: UsageSource;

    @IsOptional()
    @Type(() => Date)
    @IsDate()
    @ApiProperty({ required: false, description: '起始时间(含)' })
    from?: Date;

    @IsOptional()
    @Type(() => Date)
    @IsDate()
    @ApiProperty({ required: false, description: '结束时间(含)' })
    to?: Date;
}

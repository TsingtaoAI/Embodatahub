/**
 * 设置页的读取契约。
 *
 * 密钥类字段在后端**永远不会**以明文出现: 只给 `masked`(形如 `AKIA••••3f2a`)告诉管理员
 * 「已配置、尾号是这些」, 用来确认自己填的是哪一把。前端也据此决定输入框的占位符。
 *
 * 这里用 class 而不是 interface、并且老老实实加校验装饰器, 是有意为之: 全局的
 * GlobalResponseValidationInterceptor 会拿这份 DTO 去校验响应, 而它开着
 * `forbidNonWhitelisted`。于是「哪天有人往响应里多塞了一个明文字段」会当场变成 500,
 * 而不是悄悄漏出去 —— 对一份装着密钥的契约来说, 这个兜底比省几行装饰器值钱。
 */

import { ApiProperty } from '@nestjs/swagger';
import { Type } from 'class-transformer';
import {
    IsArray,
    IsBoolean,
    IsIn,
    IsOptional,
    IsString,
    ValidateNested,
} from 'class-validator';

export const SETTINGS_GROUP_IDS = ['verification'] as const;
export type SettingsGroupId = (typeof SETTINGS_GROUP_IDS)[number];

export const SETTINGS_FIELD_TYPES = [
    'boolean',
    'string',
    'number',
    'secret',
] as const;
export type SettingsFieldType = (typeof SETTINGS_FIELD_TYPES)[number];

export const SETTINGS_SOURCES = ['db', 'env', 'default'] as const;
/** 这个值当前从哪来: 管理员在界面填的 / `.env` 兜底 / 只是默认值。 */
export type SettingsSource = (typeof SETTINGS_SOURCES)[number];

export class SettingsFieldDto {
    @ApiProperty({ example: 'verification.sms.enabled' })
    @IsString()
    key!: string;

    @ApiProperty({ enum: SETTINGS_FIELD_TYPES, example: 'boolean' })
    @IsIn(SETTINGS_FIELD_TYPES)
    type!: SettingsFieldType;

    @ApiProperty({ enum: SETTINGS_SOURCES, example: 'default' })
    @IsIn(SETTINGS_SOURCES)
    source!: SettingsSource;

    /** 密钥字段的掩码; 非密钥或未配置时为 null。 */
    @ApiProperty({ nullable: true, example: 'AKIA••••3f2a' })
    @IsOptional()
    @IsString()
    masked!: string | null;

    @ApiProperty({ description: '当前是否有生效的值' })
    @IsBoolean()
    hasValue!: boolean;

    @ApiProperty({ description: '库里是否有显式覆盖(false 表示走的是 .env/默认)' })
    @IsBoolean()
    overridden!: boolean;

    /** 非密钥字段的明文; 密钥字段恒为 null。 */
    @ApiProperty({ nullable: true, example: 'true' })
    @IsOptional()
    @IsString()
    value!: string | null;
}

export class SettingsGroupDto {
    @ApiProperty({ enum: SETTINGS_GROUP_IDS, example: 'verification' })
    @IsIn(SETTINGS_GROUP_IDS)
    id!: SettingsGroupId;

    @ApiProperty({ type: [SettingsFieldDto] })
    @IsArray()
    @ValidateNested({ each: true })
    @Type(() => SettingsFieldDto)
    fields!: SettingsFieldDto[];

    /**
     * 密钥类字段能不能写。`SETTINGS_SECRET` 没配时为 false —— 界面据此提示管理员
     * 去配环境变量, 而不是让保存按钮默默失败。
     */
    @ApiProperty()
    @IsBoolean()
    secretWritable!: boolean;

    /** 该组的派生状态(目前只有 verification 组有)。 */
    @ApiProperty({ required: false })
    @IsOptional()
    @IsBoolean()
    smsAvailable?: boolean;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsBoolean()
    emailAvailable?: boolean;
}

export class SettingsGroupsDto {
    @ApiProperty({ type: [String], example: ['verification'] })
    @IsArray()
    @IsIn(SETTINGS_GROUP_IDS, { each: true })
    ids!: SettingsGroupId[];
}

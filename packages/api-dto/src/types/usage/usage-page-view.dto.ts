import { ApiProperty } from '@nestjs/swagger';
import { IsArray, IsString, Matches, MaxLength } from 'class-validator';

/**
 * 前端路由 beacon 的入参。只收路径 —— **模块名由服务端解析**, 不让客户端自报,
 * 否则这张表的可信度就取决于前端代码有没有被改。
 */
export class UsagePageViewDto {
    @ApiProperty({ example: '/project/8f3…/missions' })
    @IsString()
    @MaxLength(512)
    @Matches(/^\//, { message: 'path 必须以 / 开头' })
    path!: string;
}

/** beacon 的应答: 只回服务端解析出的模块名, 便于前端自查映射。 */
export class UsagePageViewResponseDto {
    @ApiProperty({ example: 'project' })
    @IsString()
    module!: string;
}

export class UsageModulesDto {
    @ApiProperty({ type: [String], example: ['project', 'mission', 'settings'] })
    @IsArray()
    @IsString({ each: true })
    ids!: string[];
}

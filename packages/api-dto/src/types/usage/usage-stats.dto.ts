import { ApiProperty } from '@nestjs/swagger';
import { Type } from 'class-transformer';
import {
    IsInt,
    IsNumber,
    IsOptional,
    IsString,
    Max,
    Min,
    ValidateNested,
} from 'class-validator';

export class UsageStatsQueryDto {
    @IsOptional()
    @IsInt()
    @Min(1)
    @Max(90)
    @Type(() => Number)
    @ApiProperty({ required: false, default: 7, description: '统计窗口天数' })
    days: number = 7;
}

/** 概览里的一行: 某模块被用了多少次。 */
export class UsageModuleCountDto {
    @ApiProperty({ example: 'project' })
    @IsString()
    module!: string;

    @ApiProperty({ example: 128 })
    @IsNumber()
    count!: number;
}

/** 概览里的一行: 某人用了多少次。 */
export class UsageUserCountDto {
    @ApiProperty({ nullable: true })
    @IsOptional()
    @IsString()
    userUuid?: string | null;

    @ApiProperty({ nullable: true })
    @IsOptional()
    @IsString()
    userName?: string | null;

    @ApiProperty({ example: 42 })
    @IsNumber()
    count!: number;
}

export class UsageStatsDto {
    @ApiProperty({ description: '统计窗口天数', example: 7 })
    @IsInt()
    days!: number;

    @ApiProperty({ description: '窗口内总事件数' })
    @IsNumber()
    total!: number;

    @ApiProperty({ type: [UsageModuleCountDto] })
    @ValidateNested({ each: true })
    @Type(() => UsageModuleCountDto)
    modules!: UsageModuleCountDto[];

    @ApiProperty({ type: [UsageUserCountDto] })
    @ValidateNested({ each: true })
    @Type(() => UsageUserCountDto)
    users!: UsageUserCountDto[];
}

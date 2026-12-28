import { ApiProperty } from '@nestjs/swagger';
import { Expose, Type } from 'class-transformer';
import {
    IsArray,
    IsDate,
    IsIn,
    IsInt,
    IsNumber,
    IsObject,
    IsOptional,
    IsString,
    IsUUID,
    Matches,
    ValidateNested,
} from 'class-validator';
import { RdsCleaningResultDto } from './rds-cleaning-result.dto';
import { RdsEpisodeDto } from './rds-episode.dto';
import { RdsFilterResultDto } from './rds-filter-result.dto';

@Expose()
export class RdsDatasetDto {
    @ApiProperty()
    @IsUUID()
    @Expose()
    uuid!: string;

    @ApiProperty()
    @IsDate()
    @Expose()
    createdAt!: Date;

    @ApiProperty()
    @IsDate()
    @Expose()
    updatedAt!: Date;

    @ApiProperty()
    @IsString()
    @Expose()
    name!: string;

    @ApiProperty({ required: false, nullable: true })
    @IsOptional()
    @IsString()
    @Expose()
    path!: string | null;

    @ApiProperty({ required: false, nullable: true })
    @IsOptional()
    @IsString()
    @Expose()
    format!: string | null;

    @ApiProperty({ required: false, nullable: true })
    @IsOptional()
    @IsString()
    @Expose()
    version!: string | null;

    @ApiProperty({ enum: ['draft', 'ready'] })
    @IsIn(['draft', 'ready'])
    @Expose()
    status!: 'draft' | 'ready';

    @ApiProperty()
    @IsInt()
    @Expose()
    totalEpisodes!: number;

    @ApiProperty()
    @IsInt()
    @Expose()
    totalFrames!: number;

    @ApiProperty()
    @IsNumber()
    @Expose()
    fps!: number;

    @ApiProperty()
    @IsString()
    @Expose()
    robotType!: string;

    // unclassified is a legacy read representation only; write validation rejects it.
    @ApiProperty({ required: false, enum: ['real', 'synthetic', 'mixed'] })
    @IsOptional()
    @IsIn(['real', 'synthetic', 'mixed'])
    @Expose()
    origin?: 'real' | 'synthetic' | 'mixed' | 'unclassified' | null;

    // Read-only alias exposed for F10.1 source filtering; origin stays canonical on writes.
    @ApiProperty({ required: false, enum: ['real', 'synthetic', 'mixed'] })
    @IsOptional()
    @IsIn(['real', 'synthetic', 'mixed'])
    @Expose()
    source?: 'real' | 'synthetic' | 'mixed' | 'unclassified' | null;

    @ApiProperty({ required: false, enum: ['real_only', 'synthetic_only'] })
    @IsOptional()
    @IsIn(['real_only', 'synthetic_only'])
    @Expose()
    authorizationGrade?: 'real_only' | 'synthetic_only' | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsInt()
    @Expose()
    excludedEpisodeCount?: number;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsString()
    @Expose()
    scene?: string | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsString()
    @Expose()
    taskVersion?: string | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsString()
    @Expose()
    generatorVersion?: string | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsString()
    @Expose()
    provenanceRef?: string | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsString()
    @Matches(/^[0-9a-f]{64}$/)
    @Expose()
    provenanceSha256?: string | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsString()
    @Expose()
    rdsProjectId?: string | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsUUID()
    @Expose()
    projectUuid?: string | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsUUID()
    @Expose()
    collectionTaskUuid?: string | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsUUID()
    @Expose()
    archiveMissionUuid?: string | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsString()
    @Expose()
    sourceType?: string | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsObject()
    @Expose()
    sourceRef?: Record<string, unknown> | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsArray()
    @Expose()
    videoKeys?: string[] | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @Expose()
    features?: Record<string, unknown> | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsNumber()
    @Expose()
    totalCost?: number | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsArray()
    @ValidateNested({ each: true })
    @Type(() => RdsEpisodeDto)
    @Expose()
    episodes?: RdsEpisodeDto[];

    @ApiProperty({ required: false })
    @IsOptional()
    @IsArray()
    @ValidateNested({ each: true })
    @Type(() => RdsCleaningResultDto)
    @Expose()
    cleaningResults?: RdsCleaningResultDto[];

    @ApiProperty({ required: false })
    @IsOptional()
    @IsArray()
    @ValidateNested({ each: true })
    @Type(() => RdsFilterResultDto)
    @Expose()
    filterResults?: RdsFilterResultDto[];
}

@Expose()
export class RdsDatasetSummaryDto {
    @ApiProperty()
    @IsUUID()
    @Expose()
    uuid!: string;

    @ApiProperty()
    @IsString()
    @Expose()
    name!: string;

    @ApiProperty({ required: false, nullable: true })
    @IsOptional()
    @IsString()
    @Expose()
    format!: string | null;

    @ApiProperty()
    @IsInt()
    @Expose()
    totalEpisodes!: number;

    @ApiProperty()
    @IsInt()
    @Expose()
    totalFrames!: number;

    @ApiProperty()
    @IsNumber()
    @Expose()
    fps!: number;

    @ApiProperty()
    @IsString()
    @Expose()
    robotType!: string;

    // unclassified is a legacy read representation only; write validation rejects it.
    @ApiProperty({ required: false, enum: ['real', 'synthetic', 'mixed'] })
    @IsOptional()
    @IsIn(['real', 'synthetic', 'mixed'])
    @Expose()
    origin?: 'real' | 'synthetic' | 'mixed' | 'unclassified' | null;

    // Read-only alias exposed for F10.1 source filtering; origin stays canonical on writes.
    @ApiProperty({ required: false, enum: ['real', 'synthetic', 'mixed'] })
    @IsOptional()
    @IsIn(['real', 'synthetic', 'mixed'])
    @Expose()
    source?: 'real' | 'synthetic' | 'mixed' | 'unclassified' | null;

    @ApiProperty({ required: false, enum: ['real_only', 'synthetic_only'] })
    @IsOptional()
    @IsIn(['real_only', 'synthetic_only'])
    @Expose()
    authorizationGrade?: 'real_only' | 'synthetic_only' | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsInt()
    @Expose()
    excludedEpisodeCount?: number;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsString()
    @Expose()
    scene?: string | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsString()
    @Expose()
    taskVersion?: string | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsString()
    @Expose()
    generatorVersion?: string | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsString()
    @Expose()
    provenanceRef?: string | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsString()
    @Matches(/^[0-9a-f]{64}$/)
    @Expose()
    provenanceSha256?: string | null;

    @ApiProperty()
    @IsInt()
    @Expose()
    passedCount!: number;

    @ApiProperty()
    @IsInt()
    @Expose()
    reviewCount!: number;

    @ApiProperty()
    @IsInt()
    @Expose()
    excludedCount!: number;

    @ApiProperty()
    @IsInt()
    @Expose()
    unscoredCount!: number;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsNumber()
    @Expose()
    totalCost?: number | null;

    @ApiProperty()
    @IsDate()
    @Expose()
    createdAt!: Date;
}

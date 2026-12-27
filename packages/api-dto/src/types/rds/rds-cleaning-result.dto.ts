import { ApiProperty } from '@nestjs/swagger';
import { Expose, Type } from 'class-transformer';
import {
    IsArray,
    IsInt,
    IsNumber,
    IsObject,
    IsOptional,
    IsString,
    IsUUID,
    ValidateNested,
} from 'class-validator';
import { RdsCostEntryDto } from './rds-cost.dto';
import { RdsReviewTraceDto } from './rds-review-trace.dto';

@Expose()
export class RdsCleaningResultDto {
    @ApiProperty()
    @IsUUID()
    @Expose()
    uuid!: string;

    @ApiProperty()
    @IsInt()
    @Expose()
    episodeIndex!: number;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsNumber()
    @Expose()
    score!: number | null;

    @ApiProperty()
    @IsString()
    @Expose()
    status!: string;

    @ApiProperty()
    @IsString()
    @Expose()
    source!: string;

    @ApiProperty({ enum: ['real', 'synthetic', 'mixed', 'unclassified'] })
    @IsString()
    @Expose()
    origin!: 'real' | 'synthetic' | 'mixed' | 'unclassified';

    @ApiProperty({ required: false })
    @IsOptional()
    @IsString()
    @Expose()
    provenanceRef!: string | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsString()
    @Expose()
    provenanceSha256!: string | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsObject()
    @Expose()
    provenanceDocument!: Record<string, unknown> | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsNumber()
    @Expose()
    fidelityValue!: number | null;

    @ApiProperty({
        enum: ['recorded', 'unavailable', 'unverified', 'unrecorded'],
    })
    @IsString()
    @Expose()
    fidelityStatus!: 'recorded' | 'unavailable' | 'unverified' | 'unrecorded';

    @ApiProperty({ required: false })
    @IsOptional()
    @IsString()
    @Expose()
    fidelityReason!: string | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @Expose()
    perAttributeScores?: Record<string, number> | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsArray()
    @Expose()
    findings?: Record<string, unknown>[] | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsString()
    @Expose()
    reviewNote?: string | null;

    @ApiProperty({ required: false, type: () => RdsReviewTraceDto })
    @IsOptional()
    @ValidateNested()
    @Type(() => RdsReviewTraceDto)
    @Expose()
    reviewTrace?: RdsReviewTraceDto | null;

    @ApiProperty({ required: false, type: () => RdsCostEntryDto })
    @IsOptional()
    @ValidateNested()
    @Type(() => RdsCostEntryDto)
    @Expose()
    cost?: RdsCostEntryDto | null;

    @ApiProperty()
    @IsString()
    @Expose()
    scorerVersion!: string;
}

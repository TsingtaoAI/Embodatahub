import { ApiProperty } from '@nestjs/swagger';
import { Type } from 'class-transformer';
import {
    IsArray,
    IsBoolean,
    IsIn,
    IsNumber,
    IsOptional,
    IsString,
    ValidateNested,
} from 'class-validator';

export class RdsReviewActorDto {
    @ApiProperty({ required: false })
    @IsOptional()
    @IsString()
    uuid?: string | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsString()
    name?: string | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsString()
    email?: string | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsString()
    role?: string | null;

    @ApiProperty()
    @IsBoolean()
    anonymous!: boolean;
}

export class RdsReviewProducerSnapshotDto {
    @ApiProperty({ enum: ['audit_event', 'label_timeline'] })
    @IsIn(['audit_event', 'label_timeline'])
    source!: 'audit_event' | 'label_timeline';

    @ApiProperty({ required: false })
    @IsOptional()
    @IsString()
    kind?: string | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsString()
    name?: string | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsString()
    version?: string | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsString()
    model_name?: string | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsString()
    model_version?: string | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsString()
    prompt_version?: string | null;
}

export class RdsReviewVlmSnapshotDto {
    @ApiProperty({ required: false })
    @IsOptional()
    @IsString()
    provider?: string | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsString()
    model?: string | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsString()
    model_version?: string | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsString()
    prompt_version?: string | null;
}

export class RdsReviewBasisEventDto {
    @ApiProperty()
    @IsString()
    event_id!: string;

    @ApiProperty()
    @IsString()
    code!: string;

    @ApiProperty()
    @IsString()
    severity!: string;

    @ApiProperty()
    @IsString()
    summary!: string;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsNumber()
    start_seconds?: number | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsNumber()
    end_seconds?: number | null;

    @ApiProperty({ type: () => RdsReviewProducerSnapshotDto })
    @ValidateNested()
    @Type(() => RdsReviewProducerSnapshotDto)
    producer!: RdsReviewProducerSnapshotDto;
}

export class RdsReviewStageDecisionDto {
    @ApiProperty({ enum: ['verify', 'approve', 'reject'] })
    @IsIn(['verify', 'approve', 'reject'])
    action!: 'verify' | 'approve' | 'reject';

    @ApiProperty({ type: () => RdsReviewActorDto })
    @ValidateNested()
    @Type(() => RdsReviewActorDto)
    actor!: RdsReviewActorDto;

    @ApiProperty()
    @IsString()
    at!: string;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsString()
    note?: string | null;

    @ApiProperty({ required: false, type: [String] })
    @IsOptional()
    @IsArray()
    @IsString({ each: true })
    basis_event_ids?: string[];

    @ApiProperty({ required: false, type: () => [RdsReviewBasisEventDto] })
    @IsOptional()
    @IsArray()
    @ValidateNested({ each: true })
    @Type(() => RdsReviewBasisEventDto)
    basis_events?: RdsReviewBasisEventDto[];

    @ApiProperty({ required: false, type: () => [RdsReviewProducerSnapshotDto] })
    @IsOptional()
    @IsArray()
    @ValidateNested({ each: true })
    @Type(() => RdsReviewProducerSnapshotDto)
    producer_snapshots?: RdsReviewProducerSnapshotDto[];

    @ApiProperty({ required: false, type: () => RdsReviewVlmSnapshotDto })
    @IsOptional()
    @ValidateNested()
    @Type(() => RdsReviewVlmSnapshotDto)
    vlm_snapshot?: RdsReviewVlmSnapshotDto | null;

    @ApiProperty({
        required: false,
        enum: ['passed', 'review', 'excluded', 'unscored'],
    })
    @IsOptional()
    @IsIn(['passed', 'review', 'excluded', 'unscored'])
    effective_status?: 'passed' | 'review' | 'excluded' | 'unscored' | null;

    @ApiProperty({ required: false, type: [String] })
    @IsOptional()
    @IsArray()
    @IsString({ each: true })
    gate_denial_reasons?: string[];
}

export class RdsReviewTraceDto {
    @ApiProperty({ required: false, type: () => RdsReviewStageDecisionDto })
    @IsOptional()
    @ValidateNested()
    @Type(() => RdsReviewStageDecisionDto)
    verification?: RdsReviewStageDecisionDto | null;

    @ApiProperty({ required: false, type: () => RdsReviewStageDecisionDto })
    @IsOptional()
    @ValidateNested()
    @Type(() => RdsReviewStageDecisionDto)
    approval?: RdsReviewStageDecisionDto | null;

    @ApiProperty({ required: false, type: () => RdsReviewStageDecisionDto })
    @IsOptional()
    @ValidateNested()
    @Type(() => RdsReviewStageDecisionDto)
    manual?: RdsReviewStageDecisionDto | null;
}

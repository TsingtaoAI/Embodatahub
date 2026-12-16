import { ApiProperty } from '@nestjs/swagger';
import { IsIn, IsInt, IsNumber, IsOptional, Min } from 'class-validator';

export class RdsCostEntryDto {
    @ApiProperty()
    @IsInt()
    @Min(0)
    episodeIndex!: number;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsInt()
    @Min(0)
    imageCount?: number | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsNumber()
    @Min(0)
    durationSeconds?: number | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsInt()
    @Min(0)
    inputTokens?: number | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsInt()
    @Min(0)
    outputTokens?: number | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsNumber()
    @Min(0)
    inputPricePerMillion?: number | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsNumber()
    @Min(0)
    outputPricePerMillion?: number | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @IsNumber()
    @Min(0)
    cost?: number | null;

    @ApiProperty({ required: false, enum: ['measured', 'estimated', 'unrecorded'] })
    @IsOptional()
    @IsIn(['measured', 'estimated', 'unrecorded'])
    costSource?: 'measured' | 'estimated' | 'unrecorded' | null;
}

import { ApiProperty } from '@nestjs/swagger';
import { Expose } from 'class-transformer';
import {
    IsArray,
    IsIn,
    IsInt,
    IsNumber,
    IsOptional,
    IsString,
    IsUUID,
    Matches,
} from 'class-validator';

@Expose()
export class RdsEpisodeDto {
    @ApiProperty()
    @IsUUID()
    @Expose()
    uuid!: string;

    @ApiProperty()
    @IsInt()
    @Expose()
    episodeIndex!: number;

    @ApiProperty()
    @IsNumber()
    @Expose()
    durationSeconds!: number;

    @ApiProperty()
    @IsInt()
    @Expose()
    length!: number;

    // unclassified is a legacy read representation only; write validation rejects it.
    @ApiProperty({ required: false, enum: ['real', 'synthetic', 'mixed'] })
    @IsOptional()
    @IsIn(['real', 'synthetic', 'mixed'])
    @Expose()
    origin?: 'real' | 'synthetic' | 'mixed' | 'unclassified' | null;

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
    @IsArray()
    @Expose()
    tasks?: string[] | null;

    @ApiProperty({ required: false })
    @IsOptional()
    @Expose()
    subtasks?: Record<string, unknown>[] | null;

    @ApiProperty()
    @IsString()
    @Expose()
    dataFile!: string;

    @ApiProperty({ required: false })
    @IsOptional()
    @Expose()
    videoFiles?: Record<string, string> | null;
}

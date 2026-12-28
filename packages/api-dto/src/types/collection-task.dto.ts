import { Type } from 'class-transformer';
import {
    IsArray,
    IsBoolean,
    IsIn,
    IsInt,
    IsNotEmpty,
    IsNumber,
    IsObject,
    IsOptional,
    IsString,
    IsUUID,
    Min,
    ValidateNested,
} from 'class-validator';

export class NewCollectionProjectDto {
    @IsString()
    @IsNotEmpty()
    name!: string;

    @IsString()
    @IsNotEmpty()
    description!: string;
}

export class EnsureCollectionArchiveMissionDto {
    @IsOptional()
    @IsUUID()
    missionUuid?: string;
}

export class CollectionFileManifestEntryDto {
    @IsString()
    @IsNotEmpty()
    relativePath!: string;

    @IsInt()
    @Min(0)
    size!: number;

    @IsOptional()
    @IsString()
    sha256?: string;
}

export class InitializeCollectionTaskDto {
    @IsString()
    @IsNotEmpty()
    name!: string;

    @IsOptional()
    @IsUUID()
    projectUuid?: string;

    @IsOptional()
    @ValidateNested()
    @Type(() => NewCollectionProjectDto)
    newProject?: NewCollectionProjectDto;

    @IsString()
    @IsNotEmpty()
    sourceType!: string;

    @IsOptional()
    @IsObject()
    sourceRef?: Record<string, unknown>;

    @IsOptional()
    @IsObject()
    config?: Record<string, unknown>;

    @IsOptional()
    @IsArray()
    @ValidateNested({ each: true })
    @Type(() => CollectionFileManifestEntryDto)
    manifest?: CollectionFileManifestEntryDto[];
}

export class CollectionTaskInitializationResponseDto {
    @IsUUID()
    taskUuid!: string;

    @IsUUID()
    projectUuid!: string;

    @IsUUID()
    missionUuid!: string;

    @IsUUID()
    datasetUuid!: string;

    @IsIn([
        'draft',
        'uploading',
        'paused',
        'validating',
        'processing',
        'ready',
        'failed',
        'cancelled',
    ])
    status!:
        | 'draft'
        | 'uploading'
        | 'paused'
        | 'validating'
        | 'processing'
        | 'ready'
        | 'failed'
        | 'cancelled';

    @IsIn(['draft', 'ready'])
    datasetStatus!: 'draft' | 'ready';
}

export class CollectionUploadSessionDto {
    @IsUUID()
    taskUuid!: string;

    @IsOptional()
    @IsString()
    uploadSessionId?: string;
}

export class CollectionUploadFileCredentialDto {
    @IsString()
    relativePath!: string;

    @IsString()
    objectKey!: string;

    @IsInt()
    @Min(0)
    size!: number;

    @IsOptional()
    @IsObject()
    accessCredentials?: {
        accessKey: string;
        secretKey: string;
        sessionToken: string;
    } | null;

    @IsOptional()
    @IsString()
    multipartUploadId?: string;

    @IsOptional()
    @IsArray()
    @ValidateNested({ each: true })
    @Type(() => CollectionUploadPartDto)
    completedParts?: CollectionUploadPartDto[];

    @IsOptional()
    @IsBoolean()
    uploaded?: boolean;
}

export class CollectionUploadSessionResponseDto {
    @IsUUID()
    uploadSessionId!: string;

    @IsString()
    endpoint!: string;

    @IsString()
    bucket!: string;

    @IsString()
    region!: string;

    @IsArray()
    @ValidateNested({ each: true })
    @Type(() => CollectionUploadFileCredentialDto)
    files!: CollectionUploadFileCredentialDto[];
}

export class CollectionUploadProgressDto {
    @IsUUID()
    uploadSessionId!: string;

    @IsString()
    relativePath!: string;

    @IsString()
    multipartUploadId!: string;

    @IsArray()
    @ValidateNested({ each: true })
    @Type(() => CollectionUploadPartDto)
    completedParts!: CollectionUploadPartDto[];

    @IsOptional()
    @IsBoolean()
    uploaded!: boolean;
}

export class CollectionUploadPartDto {
    @IsInt()
    @Min(1)
    partNumber!: number;

    @IsString()
    etag!: string;
}

export class FinalizeCollectionDatasetDto {
    @IsString()
    @IsNotEmpty()
    path!: string;

    @IsString()
    @IsNotEmpty()
    format!: string;

    @IsString()
    @IsNotEmpty()
    version!: string;

    @IsInt()
    @Min(0)
    totalEpisodes!: number;

    @IsInt()
    @Min(0)
    totalFrames!: number;

    @IsNumber()
    @Min(0)
    fps!: number;

    @IsString()
    robotType!: string;

    @IsIn(['real', 'synthetic', 'mixed'])
    origin!: 'real' | 'synthetic' | 'mixed';

    @IsOptional()
    @IsString()
    provenanceRef?: string | null;

    @IsOptional()
    @IsString()
    provenanceSha256?: string | null;
}

export class FinalizeCollectionTaskDto {
    @IsUUID()
    taskUuid!: string;

    @IsArray()
    @ValidateNested({ each: true })
    @Type(() => CollectionFileManifestEntryDto)
    uploadedFiles!: CollectionFileManifestEntryDto[];

    @ValidateNested()
    @Type(() => FinalizeCollectionDatasetDto)
    dataset!: FinalizeCollectionDatasetDto;
}

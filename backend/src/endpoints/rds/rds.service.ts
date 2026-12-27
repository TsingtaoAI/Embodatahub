import {
    CleaningStatus,
    ProjectEntity,
    RdsAccessAuditEntity,
    RdsCleaningResultEntity,
    RdsDatasetEntity,
    RdsEpisodeEntity,
    RdsFilterResultEntity,
} from '@rslstudio/backend-common';
// RDS service: handles dataset metadata, cleaning & filter result persistence
import {
    BadRequestException,
    ConflictException,
    ForbiddenException,
    Injectable,
    NotFoundException,
} from '@nestjs/common';
import { InjectRepository } from '@nestjs/typeorm';
import {
    CreateRdsCleaningResultDto,
    CreateRdsDatasetDto,
    CreateRdsFilterResultDto,
    RdsCleaningResultDto,
    RdsCleaningSummaryDto,
    RdsDatasetDto,
    RdsDatasetSummaryDto,
    RdsEpisodeDto,
    RdsFilterResultDto,
    SaveRdsResultsDto,
    validateProvenanceDocument,
    validateRdsOriginDeclaration,
} from '@rslstudio/api-dto';
import { DataSource, Repository } from 'typeorm';

interface OriginDeclaration {
    origin?: 'real' | 'synthetic' | 'mixed' | 'unclassified' | null;
    provenanceRef?: string | null;
    provenanceSha256?: string | null;
}

export interface RdsDatasetFilters {
    source?: string | null;
    fidelityStatus?: string | null;
    scene?: string | null;
    task?: string | null;
    grade?: string | null;
    actorUuid?: string;
}

export interface RdsProvenanceFilters {
    source?: string | null;
    fidelityStatus?: string | null;
    grade?: string | null;
    actorUuid?: string;
}

export interface RdsSignalProvenanceResult {
    signal: string;
    source: string;
    derivation: string;
    reference: string | null;
}

export interface RdsEpisodeProvenanceResult {
    episodeIndex: number;
    origin: 'real' | 'synthetic' | 'mixed' | 'unclassified';
    provenanceRef: string | null;
    provenanceSha256: string | null;
    fidelityValue: number | null;
    fidelityStatus: string;
    fidelityReason: string | null;
    provenanceStatus: 'recorded' | 'unclassified';
    signals: RdsSignalProvenanceResult[];
}

export interface RdsDatasetProvenanceResult {
    projectUuid: string;
    datasetUuid: string;
    authorizationGrade: 'real_only' | 'synthetic_only' | null;
    excludedEpisodeCount: number;
    episodes: RdsEpisodeProvenanceResult[];
}

export interface RdsArchiveBundleSummary {
    bundleId: string;
    datasetUuid: string;
    episodeIndex: number;
    status: string;
    archiveStatus: string;
    bundleRef: string | null;
    bundleSha256: string | null;
    missingMembers: string[];
    error: string | null;
}

export interface RdsProjectCostReport {
    projectUuid: string;
    authorizationGrade: RdsAuthorizationGrade | null;
    episodes: Array<{
        datasetUuid: string;
        episodeIndex: number;
        cost: number | null;
        costSource: 'measured' | 'estimated' | 'unrecorded';
    }>;
    totals: {
        projectTotal: number;
        measured: number;
        estimated: number;
        unrecordedCount: number;
    };
    calibrationStatus: 'calibrated' | 'uncalibrated';
    calibrationErrorMargin: number | null;
    budgetEvents: Array<Record<string, unknown>>;
}

type RdsAuthorizationGrade = 'real_only' | 'synthetic_only';

const GRADE_SOURCE: Readonly<
    Record<RdsAuthorizationGrade, 'real' | 'synthetic'>
> = {
    real_only: 'real',
    synthetic_only: 'synthetic',
};

const RDS_SOURCE_VALUES: ReadonlySet<string> = new Set([
    'real',
    'synthetic',
    'mixed',
    'unclassified',
]);
const RDS_FIDELITY_STATUS_VALUES: ReadonlySet<string> = new Set([
    'recorded',
    'unavailable',
    'unverified',
    'unrecorded',
]);

function normalizeOptionalText(
    value: string | null | undefined,
): string | null {
    if (typeof value !== 'string') {
        return null;
    }
    const trimmed = value.trim();
    return trimmed.length > 0 ? trimmed : null;
}

/** Legacy rows have no stored origin and are exposed as unclassified on reads. */
function readOrigin(
    origin: string | null | undefined,
): 'real' | 'synthetic' | 'mixed' | 'unclassified' {
    if (origin === 'real' || origin === 'synthetic' || origin === 'mixed') {
        return origin;
    }
    return 'unclassified';
}

const CLEANING_STATUSES: ReadonlySet<string> = new Set([
    'passed',
    'review',
    'excluded',
    'unscored',
]);

function isCleaningStatus(status: string): status is CleaningStatus {
    return CLEANING_STATUSES.has(status);
}

function parseCleaningStatus(status: string, label: string): CleaningStatus {
    if (!isCleaningStatus(status)) {
        throw new BadRequestException(
            `Invalid cleaning status for ${label}: ${status}`,
        );
    }
    return status;
}

function assertMatchingCostEpisodeIndex(
    result: CreateRdsCleaningResultDto,
    label: string,
): void {
    if (!result.cost) {
        return;
    }
    if (result.cost.episodeIndex !== result.episodeIndex) {
        throw new BadRequestException(
            `${label}.cost.episodeIndex must match ${label}.episodeIndex`,
        );
    }
}

function assertValidFidelityDeclaration(
    result: CreateRdsCleaningResultDto,
    label: string,
): void {
    const supplied =
        result.fidelityValue !== undefined ||
        result.fidelityStatus !== undefined ||
        result.fidelityReason !== undefined;
    if (!supplied) {
        return;
    }
    if (
        result.fidelityValue !== undefined &&
        result.fidelityValue !== null &&
        (!Number.isFinite(result.fidelityValue) ||
            result.fidelityValue < 0 ||
            result.fidelityValue > 1)
    ) {
        throw new BadRequestException(
            `${label}.fidelityValue must be between 0 and 1`,
        );
    }
    if (
        result.fidelityStatus === 'unavailable' &&
        !normalizeOptionalText(result.fidelityReason)
    ) {
        throw new BadRequestException(
            `${label}.fidelityReason is required when fidelityStatus is unavailable`,
        );
    }
}

function assertValidCleaningProvenanceDocument(
    result: CreateRdsCleaningResultDto,
    label: string,
): void {
    if (!result.provenanceDocument) {
        return;
    }
    const validation = validateProvenanceDocument(result.provenanceDocument);
    if (!validation.valid) {
        throw new BadRequestException(
            `Invalid provenance document for ${label}: ${validation.errors.join('; ')}`,
        );
    }
    if (result.provenanceDocument.asset_type !== 'episode') {
        throw new BadRequestException(
            `${label}.provenanceDocument must describe an episode`,
        );
    }
    if (!result.origin) {
        throw new BadRequestException(
            `${label}.origin is required with a provenance document`,
        );
    }
    if (result.provenanceDocument.source !== result.origin) {
        throw new BadRequestException(
            `${label}.provenanceDocument.source must match ${label}.origin`,
        );
    }
}

function calculateTotalCost(results: RdsCleaningResultEntity[]): number {
    const sum = results.reduce((total, result) => {
        const cost = result.cost as { cost?: number | null } | null | undefined;
        return total + (cost?.cost ?? 0);
    }, 0);
    return Number(sum.toFixed(8));
}

/** Validate only declarations actually supplied at the RDS ingestion boundary. */
function assertValidOriginDeclaration(
    label: string,
    declaration: OriginDeclaration | undefined | null,
): void {
    if (!declaration) {
        return;
    }
    const supplied =
        declaration.origin !== undefined ||
        declaration.provenanceRef !== undefined ||
        declaration.provenanceSha256 !== undefined;
    if (!supplied) {
        return;
    }
    const validation = validateRdsOriginDeclaration(declaration);
    if (!validation.valid) {
        throw new BadRequestException(
            `Invalid provenance declaration for ${label}: ${validation.errors.join('; ')}`,
        );
    }
}

function assertRequiredOriginDeclaration(
    label: string,
    declaration: OriginDeclaration | undefined | null,
): void {
    if (!declaration?.origin) {
        throw new BadRequestException(`Missing required origin for ${label}`);
    }
    assertValidOriginDeclaration(label, declaration);
}

function datasetEntityToDto(entity: RdsDatasetEntity): RdsDatasetDto {
    return {
        uuid: entity.uuid,
        createdAt: entity.createdAt,
        updatedAt: entity.updatedAt,
        name: entity.name,
        path: entity.path,
        format: entity.format,
        version: entity.version,
        totalEpisodes: entity.totalEpisodes,
        totalFrames: entity.totalFrames,
        fps: entity.fps,
        robotType: entity.robotType,
        origin: readOrigin(entity.origin),
        source: readOrigin(entity.origin),
        scene: entity.scene ?? null,
        taskVersion: entity.taskVersion ?? null,
        generatorVersion: entity.generatorVersion ?? null,
        provenanceRef: entity.provenanceRef ?? null,
        provenanceSha256: entity.provenanceSha256 ?? null,
        rdsProjectId: entity.rdsProjectId ?? null,
        videoKeys: entity.videoKeys,
        features: entity.features,
        totalCost: entity.totalCost ?? null,
        episodes: entity.episodes?.map((episode) =>
            episodeEntityToDto(episode),
        ),
        cleaningResults: entity.cleaningResults?.map((result) =>
            cleaningResultEntityToDto(result),
        ),
        filterResults: entity.filterResults?.map((result) =>
            filterResultEntityToDto(result),
        ),
    };
}

function datasetEntityToSummary(
    entity: RdsDatasetEntity,
): RdsDatasetSummaryDto {
    const results = entity.cleaningResults ?? [];
    return {
        uuid: entity.uuid,
        name: entity.name,
        format: entity.format,
        totalEpisodes: entity.totalEpisodes,
        totalFrames: entity.totalFrames,
        fps: entity.fps,
        robotType: entity.robotType,
        origin: readOrigin(entity.origin),
        source: readOrigin(entity.origin),
        scene: entity.scene ?? null,
        taskVersion: entity.taskVersion ?? null,
        generatorVersion: entity.generatorVersion ?? null,
        provenanceRef: entity.provenanceRef ?? null,
        provenanceSha256: entity.provenanceSha256 ?? null,
        passedCount: results.filter((r) => r.status === 'passed').length,
        reviewCount: results.filter((r) => r.status === 'review').length,
        excludedCount: results.filter((r) => r.status === 'excluded').length,
        unscoredCount: results.filter((r) => r.status === 'unscored').length,
        totalCost: entity.totalCost ?? null,
        createdAt: entity.createdAt,
    };
}

function episodeEntityToDto(entity: RdsEpisodeEntity): RdsEpisodeDto {
    return {
        uuid: entity.uuid,
        episodeIndex: entity.episodeIndex,
        durationSeconds: entity.durationSeconds,
        length: entity.length,
        tasks: entity.tasks,
        subtasks:
            entity.subtasks?.filter(
                (item) => item.view !== 'label-timeline-summary',
            ) ?? null,
        dataFile: entity.dataFile,
        origin: readOrigin(entity.origin),
        provenanceRef: entity.provenanceRef ?? null,
        provenanceSha256: entity.provenanceSha256 ?? null,
        videoFiles: entity.videoFiles,
    };
}

function cleaningResultEntityToDto(
    entity: RdsCleaningResultEntity,
): RdsCleaningResultDto {
    return {
        uuid: entity.uuid,
        episodeIndex: entity.episodeIndex,
        score: entity.score,
        status: entity.status,
        source: entity.source,
        origin: readOrigin(entity.origin),
        provenanceRef: entity.provenanceRef ?? null,
        provenanceSha256: entity.provenanceSha256 ?? null,
        provenanceDocument: entity.provenanceDocument ?? null,
        fidelityValue: entity.fidelityValue ?? null,
        fidelityStatus:
            entity.fidelityStatus === 'recorded' ||
            entity.fidelityStatus === 'unavailable' ||
            entity.fidelityStatus === 'unverified'
                ? entity.fidelityStatus
                : 'unrecorded',
        fidelityReason: entity.fidelityReason ?? null,
        perAttributeScores: entity.perAttributeScores,
        findings: entity.findings,
        reviewNote: entity.reviewNote,
        reviewTrace: entity.reviewTrace ?? null,
        cost: (entity.cost as RdsCleaningResultDto['cost']) ?? null,
        scorerVersion: entity.scorerVersion,
    };
}

function filterResultEntityToDto(
    entity: RdsFilterResultEntity,
): RdsFilterResultDto {
    return {
        uuid: entity.uuid,
        episodeIndex: entity.episodeIndex,
        stageId: entity.stageId,
        count: entity.count,
        skippedReason: entity.skippedReason,
        findings: entity.findings,
    };
}

@Injectable()
export class RdsService {
    constructor(
        @InjectRepository(RdsDatasetEntity)
        private datasetRepository: Repository<RdsDatasetEntity>,
        @InjectRepository(RdsFilterResultEntity)
        private filterResultRepository: Repository<RdsFilterResultEntity>,
        @InjectRepository(ProjectEntity)
        private projectRepository: Repository<ProjectEntity>,
        private readonly dataSource: DataSource,
    ) {}

    /** 创建数据集记录（RDS Python 导入后调用） */
    async createDataset(dto: CreateRdsDatasetDto): Promise<RdsDatasetDto> {
        assertRequiredOriginDeclaration('dataset', dto);
        const project = await this.projectRepository.findOneOrFail({
            where: { uuid: dto.projectUuid },
        });

        const dataset = this.datasetRepository.create({
            name: dto.name,
            path: dto.path,
            format: dto.format,
            version: dto.version,
            totalEpisodes: dto.totalEpisodes,
            totalFrames: dto.totalFrames,
            fps: dto.fps,
            robotType: dto.robotType,
            origin: dto.origin ?? null,
            provenanceRef: dto.provenanceRef ?? null,
            provenanceSha256: dto.provenanceSha256 ?? null,
            rdsProjectId: dto.rdsProjectId ?? null,
            scene: normalizeOptionalText(dto.scene),
            taskVersion: normalizeOptionalText(dto.taskVersion),
            generatorVersion: normalizeOptionalText(dto.generatorVersion),
            videoKeys: dto.videoKeys ?? null,
            features: dto.features ?? null,
            project,
        });

        const saved = await this.datasetRepository.save(dataset);
        return datasetEntityToDto(saved);
    }

    async setProjectAuthorizationGrade(
        projectUuid: string,
        grade: RdsAuthorizationGrade,
    ): Promise<void> {
        if (grade !== 'real_only' && grade !== 'synthetic_only') {
            throw new BadRequestException('Invalid RDS authorization grade');
        }
        const result = await this.projectRepository.update(
            { uuid: projectUuid },
            { rdsAuthorizationGrade: grade },
        );
        if (result.affected === 0) {
            throw new NotFoundException(`项目 ${projectUuid} 未找到`);
        }
    }

    async getDatasetProjectUuid(uuid: string): Promise<string> {
        const dataset = await this.datasetRepository.findOne({
            where: { uuid },
            relations: ['project'],
        });
        if (!dataset) {
            throw new NotFoundException(`数据集 ${uuid} 未找到`);
        }
        return dataset.project.uuid;
    }

    async listArchiveBundles(
        projectUuid: string,
        cookie: string,
    ): Promise<RdsArchiveBundleSummary[]> {
        const project = await this.projectRepository.findOneOrFail({
            where: { uuid: projectUuid },
        });
        const datasets = await this.datasetRepository.find({
            where: { project: { uuid: projectUuid } },
            relations: ['episodes', 'cleaningResults'],
        });
        const result: RdsArchiveBundleSummary[] = [];
        for (const dataset of datasets) {
            if (!dataset.rdsProjectId) continue;
            const response = await fetch(
                `${process.env.RDS_BACKEND_URL ?? 'http://rds-backend:8000'}/api/projects/${encodeURIComponent(dataset.rdsProjectId)}/archive`,
                { headers: { Cookie: cookie } },
            );
            if (!response.ok) {
                throw new ConflictException('RDS archive state is unavailable');
            }
            const archive = (await response.json()) as {
                items?: Array<Record<string, unknown>>;
            };
            const grade = project.rdsAuthorizationGrade ?? null;
            const allowed = this.datasetEpisodeSelection(
                dataset,
                grade,
            ).allowedEpisodes;
            const allowedIndexes = new Set(allowed.map((episode) => episode.episodeIndex));
            for (const item of archive.items ?? []) {
                const episodeIndex = Number(item.episode_index);
                if (
                    !Number.isInteger(episodeIndex) ||
                    !allowedIndexes.has(episodeIndex)
                ) {
                    continue;
                }
                result.push({
                    bundleId: `${dataset.uuid}~${episodeIndex}`,
                    datasetUuid: dataset.uuid,
                    episodeIndex,
                    status:
                        typeof item.bundle_status === 'string'
                            ? item.bundle_status
                            : 'legacy_unverified',
                    archiveStatus:
                        typeof item.status === 'string' ? item.status : 'unknown',
                    bundleRef:
                        typeof item.bundle_ref === 'string'
                            ? item.bundle_ref
                            : null,
                    bundleSha256:
                        typeof item.bundle_sha256 === 'string'
                            ? item.bundle_sha256
                            : null,
                    missingMembers: Array.isArray(item.missing_members)
                        ? item.missing_members.filter(
                              (value): value is string =>
                                  typeof value === 'string',
                          )
                        : [],
                    error:
                        typeof item.bundle_error === 'string'
                            ? item.bundle_error
                            : null,
                });
            }
        }
        return result;
    }

    async getProjectCosts(
        projectUuid: string,
        cookie: string,
    ): Promise<RdsProjectCostReport> {
        const project = await this.projectRepository.findOneOrFail({
            where: { uuid: projectUuid },
        });
        const datasets = await this.datasetRepository.find({
            where: { project: { uuid: projectUuid } },
            relations: ['episodes', 'cleaningResults'],
        });
        const episodes: RdsProjectCostReport['episodes'] = [];
        const budgetEvents: Array<Record<string, unknown>> = [];
        const seenRdsProjects = new Set<string>();
        let calibrationStatus: 'calibrated' | 'uncalibrated' = 'uncalibrated';
        let calibrationErrorMargin: number | null = null;
        for (const dataset of datasets) {
            const allowed = this.datasetEpisodeSelection(
                dataset,
                project.rdsAuthorizationGrade ?? null,
            ).allowedEpisodes;
            const results = new Map(
                (dataset.cleaningResults ?? []).map((result) => [
                    result.episodeIndex,
                    result,
                ]),
            );
            for (const episode of allowed) {
                const rawCost = results.get(episode.episodeIndex)?.cost as
                    | { cost?: unknown; costSource?: unknown }
                    | null
                    | undefined;
                const costSource =
                    (rawCost?.costSource === 'measured' ||
                    rawCost?.costSource === 'estimated') &&
                    typeof rawCost.cost === 'number'
                        ? rawCost.costSource
                        : 'unrecorded';
                episodes.push({
                    datasetUuid: dataset.uuid,
                    episodeIndex: episode.episodeIndex,
                    cost:
                        costSource === 'unrecorded'
                            ? null
                            : (rawCost?.cost as number),
                    costSource,
                });
            }
            if (
                dataset.rdsProjectId &&
                !seenRdsProjects.has(dataset.rdsProjectId)
            ) {
                seenRdsProjects.add(dataset.rdsProjectId);
                const response = await fetch(
                    `${process.env.RDS_BACKEND_URL ?? 'http://rds-backend:8000'}/api/projects/${encodeURIComponent(dataset.rdsProjectId)}/costs/budget-events`,
                    { headers: { Cookie: cookie } },
                );
                if (!response.ok) {
                    throw new ConflictException(
                        'RDS budget history is unavailable',
                    );
                }
                const payload = (await response.json()) as {
                    events?: Array<Record<string, unknown>>;
                    calibration?: {
                        status?: unknown;
                        calibration_version?: unknown;
                        error_margin?: unknown;
                    };
                };
                budgetEvents.push(...(payload.events ?? []));
                const calibration = payload.calibration;
                if (
                    calibration?.status === 'calibrated' &&
                    typeof calibration.calibration_version === 'string' &&
                    calibration.calibration_version.length > 0 &&
                    typeof calibration.error_margin === 'number' &&
                    Number.isFinite(calibration.error_margin) &&
                    calibration.error_margin >= 0
                ) {
                    calibrationStatus = 'calibrated';
                    calibrationErrorMargin = calibration.error_margin;
                }
            }
        }
        const measured = episodes
            .filter((entry) => entry.costSource === 'measured')
            .reduce((total, entry) => total + (entry.cost ?? 0), 0);
        const estimated = episodes
            .filter((entry) => entry.costSource === 'estimated')
            .reduce((total, entry) => total + (entry.cost ?? 0), 0);
        return {
            projectUuid,
            authorizationGrade: project.rdsAuthorizationGrade ?? null,
            episodes,
            totals: {
                projectTotal: measured + estimated,
                measured,
                estimated,
                unrecordedCount: episodes.filter(
                    (entry) => entry.costSource === 'unrecorded',
                ).length,
            },
            calibrationStatus,
            calibrationErrorMargin,
            budgetEvents,
        };
    }

    async downloadArchiveBundle(
        bundleId: string,
        cookie: string,
        actorUuid: string,
    ): Promise<{ content: Buffer; filename: string }> {
        const match = /^([0-9a-f-]+)~(\d+)$/.exec(bundleId);
        if (!match) throw new NotFoundException('Archive bundle not found');
        const [, datasetUuid, rawEpisodeIndex] = match;
        const episodeIndex = Number(rawEpisodeIndex);
        const dataset = await this.datasetRepository.findOne({
            where: { uuid: datasetUuid },
            relations: ['project', 'episodes', 'cleaningResults'],
        });
        if (!dataset?.rdsProjectId) {
            throw new NotFoundException('Archive bundle not found');
        }
        const grade = dataset.project.rdsAuthorizationGrade ?? null;
        const allowed = this.datasetEpisodeSelection(dataset, grade).allowedEpisodes;
        if (!allowed.some((episode) => episode.episodeIndex === episodeIndex)) {
            const reason = 'Episode is outside the project authorization grade';
            await this.recordArchiveDownloadRefusal(
                dataset.project.uuid,
                actorUuid,
                grade,
                bundleId,
                reason,
            );
            throw new ForbiddenException(reason);
        }
        const response = await fetch(
            `${process.env.RDS_BACKEND_URL ?? 'http://rds-backend:8000'}/api/projects/${encodeURIComponent(dataset.rdsProjectId)}/archive/${episodeIndex}/download`,
            { headers: { Cookie: cookie } },
        );
        if (response.status === 404) {
            const reason = 'Archive bundle not found';
            await this.recordArchiveDownloadRefusal(
                dataset.project.uuid,
                actorUuid,
                grade,
                bundleId,
                reason,
            );
            throw new NotFoundException(reason);
        }
        if (response.status === 409) {
            const reason = await response.text();
            await this.recordArchiveDownloadRefusal(
                dataset.project.uuid,
                actorUuid,
                grade,
                bundleId,
                reason || 'Archive bundle is incomplete or unavailable',
            );
            throw new ConflictException(reason);
        }
        if (!response.ok) {
            const reason = `RDS archive download failed with HTTP ${response.status}`;
            await this.recordArchiveDownloadRefusal(
                dataset.project.uuid,
                actorUuid,
                grade,
                bundleId,
                reason,
            );
            throw new ConflictException('RDS archive download failed');
        }
        const content = Buffer.from(await response.arrayBuffer());
        await this.dataSource.getRepository(RdsAccessAuditEntity).save({
            projectUuid: dataset.project.uuid,
            actorUuid,
            scope: 'archive_bundle_download',
            requestedGrade: grade,
            source: null,
            reason: 'Authorized archive evidence bundle downloaded',
            outcome: 'downloaded',
            bundleId,
            artifact: bundleId,
        });
        return {
            content,
            filename: `archive-bundle-${episodeIndex}.zip`,
        };
    }

    async recordArchiveAccessRefusal(
        projectUuid: string,
        actorUuid: string,
        bundleId: string,
        reason: string,
    ): Promise<void> {
        await this.recordArchiveDownloadRefusal(
            projectUuid,
            actorUuid,
            null,
            bundleId,
            reason,
        );
    }

    private async recordArchiveDownloadRefusal(
        projectUuid: string,
        actorUuid: string,
        grade: RdsAuthorizationGrade | null,
        bundleId: string,
        reason: string,
    ): Promise<void> {
        await this.dataSource.getRepository(RdsAccessAuditEntity).save({
            projectUuid,
            actorUuid,
            scope: 'archive_bundle_download',
            requestedGrade: grade,
            source: null,
            reason,
            outcome: 'refused',
            bundleId,
            artifact: bundleId,
        });
    }

    private async resolveAuthorizationGrade(
        project: ProjectEntity,
        requestedGrade: string | null | undefined,
        actorUuid: string,
        scope: string,
    ): Promise<RdsAuthorizationGrade | null> {
        const configuredGrade = project.rdsAuthorizationGrade ?? null;
        const gradeRequested = normalizeOptionalText(requestedGrade);
        if (gradeRequested === null) {
            return configuredGrade;
        }
        const reason =
            gradeRequested !== 'real_only' &&
            gradeRequested !== 'synthetic_only'
                ? `unsupported requested grade ${gradeRequested}`
                : configuredGrade === null
                  ? 'project has no synchronized RDS authorization grade'
                  : configuredGrade !== gradeRequested
                    ? `requested grade ${gradeRequested} does not match project grade ${configuredGrade}`
                    : null;
        if (reason !== null) {
            await this.dataSource.getRepository(RdsAccessAuditEntity).save({
                projectUuid: project.uuid,
                actorUuid,
                scope,
                requestedGrade: gradeRequested,
                source: null,
                reason,
            });
            throw new ForbiddenException(reason);
        }
        return configuredGrade;
    }

    private datasetEpisodeSelection(
        dataset: RdsDatasetEntity,
        grade: RdsAuthorizationGrade | null,
    ): { allowedEpisodes: RdsEpisodeEntity[]; excludedCount: number } {
        const allEpisodes = dataset.episodes ?? [];
        if (grade === null) {
            return { allowedEpisodes: allEpisodes, excludedCount: 0 };
        }
        const source = GRADE_SOURCE[grade];
        const allowedEpisodes = allEpisodes.filter((episode) => {
            const cleaning = (dataset.cleaningResults ?? []).find(
                (result) => result.episodeIndex === episode.episodeIndex,
            );
            return readOrigin(cleaning?.origin ?? episode.origin) === source;
        });
        return {
            allowedEpisodes,
            excludedCount: allEpisodes.length - allowedEpisodes.length,
        };
    }

    /** 保存完整的结构化处理结果（RDS Python 回写） */
    async saveResults(
        datasetUuid: string,
        dto: SaveRdsResultsDto,
    ): Promise<RdsDatasetDto> {
        assertValidOriginDeclaration('dataset', dto.dataset);
        for (const [index, episode] of dto.episodes.entries()) {
            assertRequiredOriginDeclaration(
                `episodes[${String(index)}]`,
                episode,
            );
        }
        const cleaningResults = dto.cleaningResults ?? [];
        for (const [index, result] of cleaningResults.entries()) {
            assertValidOriginDeclaration(
                `cleaningResults[${String(index)}]`,
                result,
            );
            assertValidCleaningProvenanceDocument(
                result,
                `cleaningResults[${String(index)}]`,
            );
            assertValidFidelityDeclaration(
                result,
                `cleaningResults[${String(index)}]`,
            );
            assertMatchingCostEpisodeIndex(
                result,
                `cleaningResults[${String(index)}]`,
            );
        }
        return this.dataSource
            .transaction(async (manager) => {
                const dataset = await manager.findOneOrFail(RdsDatasetEntity, {
                    where: { uuid: datasetUuid },
                });

                // 更新数据集元信息
                dataset.totalEpisodes = dto.dataset.totalEpisodes;
                dataset.totalFrames = dto.dataset.totalFrames;
                dataset.fps = dto.dataset.fps;
                if (dto.dataset.origin !== undefined) {
                    dataset.origin = dto.dataset.origin ?? null;
                }
                if (dto.dataset.provenanceRef !== undefined) {
                    dataset.provenanceRef = dto.dataset.provenanceRef ?? null;
                }
                if (dto.dataset.provenanceSha256 !== undefined) {
                    dataset.provenanceSha256 =
                        dto.dataset.provenanceSha256 ?? null;
                }
                if (dto.dataset.rdsProjectId !== undefined) {
                    dataset.rdsProjectId = dto.dataset.rdsProjectId ?? null;
                }
                if (dto.dataset.scene !== undefined) {
                    dataset.scene = normalizeOptionalText(dto.dataset.scene);
                }
                if (dto.dataset.taskVersion !== undefined) {
                    dataset.taskVersion = normalizeOptionalText(
                        dto.dataset.taskVersion,
                    );
                }
                if (dto.dataset.generatorVersion !== undefined) {
                    dataset.generatorVersion = normalizeOptionalText(
                        dto.dataset.generatorVersion,
                    );
                }

                // 保存 Episodes
                if (dto.episodes.length > 0) {
                    await manager.delete(RdsEpisodeEntity, {
                        dataset: { uuid: datasetUuid },
                    });
                    const episodes = dto.episodes.map((ep) => {
                        const entity = new RdsEpisodeEntity();
                        entity.dataset = dataset;
                        entity.episodeIndex = ep.episodeIndex;
                        entity.durationSeconds = ep.durationSeconds;
                        entity.length = ep.length;
                        entity.tasks = ep.tasks ?? null;
                        entity.subtasks = ep.subtasks ?? null;
                        entity.dataFile = ep.dataFile;
                        entity.origin = ep.origin ?? null;
                        entity.provenanceRef = ep.provenanceRef ?? null;
                        entity.provenanceSha256 = ep.provenanceSha256 ?? null;
                        entity.videoFiles = ep.videoFiles ?? null;
                        return entity;
                    });
                    await manager.save(RdsEpisodeEntity, episodes);
                }

                // 保存清洗结果（空数组同样代表替换，旧结果必须删除）
                await manager.delete(RdsCleaningResultEntity, {
                    dataset: { uuid: datasetUuid },
                });
                const resultEntities = cleaningResults.map((result, index) => {
                    const entity = new RdsCleaningResultEntity();
                    entity.dataset = dataset;
                    entity.episodeIndex = result.episodeIndex;
                    entity.score = result.score ?? null;
                    entity.status = parseCleaningStatus(
                        result.status,
                        `cleaningResults[${String(index)}]`,
                    );
                    entity.source = result.source;
                    entity.origin = result.origin ?? null;
                    entity.provenanceRef = result.provenanceRef ?? null;
                    entity.provenanceSha256 = result.provenanceSha256 ?? null;
                    entity.provenanceDocument =
                        result.provenanceDocument ?? null;
                    entity.fidelityValue = result.fidelityValue ?? null;
                    entity.fidelityStatus = result.fidelityStatus ?? null;
                    entity.fidelityReason = result.fidelityReason ?? null;
                    entity.perAttributeScores =
                        result.perAttributeScores ?? null;
                    entity.findings = result.findings ?? null;
                    entity.reviewNote = result.reviewNote ?? null;
                    entity.reviewTrace = result.reviewTrace ?? null;
                    entity.cost = result.cost ?? null;
                    entity.scorerVersion = result.scorerVersion;
                    return entity;
                });
                const savedResults =
                    resultEntities.length > 0
                        ? await manager.save(
                              RdsCleaningResultEntity,
                              resultEntities,
                          )
                        : [];
                dataset.totalCost = calculateTotalCost(savedResults);
                await manager.save(RdsDatasetEntity, dataset);

                // 保存过滤结果
                if (dto.filterResults.length > 0) {
                    await manager.delete(RdsFilterResultEntity, {
                        dataset: { uuid: datasetUuid },
                    });
                    const filters = dto.filterResults.map((f) => {
                        const entity = new RdsFilterResultEntity();
                        entity.dataset = dataset;
                        entity.episodeIndex = f.episodeIndex;
                        entity.stageId = f.stageId;
                        entity.count = f.count;
                        entity.skippedReason = f.skippedReason ?? '';
                        entity.findings = f.findings ?? null;
                        return entity;
                    });
                    await manager.save(RdsFilterResultEntity, filters);
                }

                return manager.findOneOrFail(RdsDatasetEntity, {
                    where: { uuid: datasetUuid },
                    relations: ['episodes', 'cleaningResults', 'filterResults'],
                });
            })
            .then((entity) => datasetEntityToDto(entity));
    }

    /** 获取项目下的所有数据集摘要，可按来源、场景、任务筛选 */
    async getDatasetsByProject(
        projectUuid: string,
        filters: RdsDatasetFilters = {},
    ): Promise<RdsDatasetSummaryDto[]> {
        const source = normalizeOptionalText(filters.source);
        if (source !== null && !RDS_SOURCE_VALUES.has(source)) {
            throw new BadRequestException(
                `Invalid source filter: ${source}; expected real, synthetic, mixed or unclassified`,
            );
        }
        const fidelityStatus = normalizeOptionalText(filters.fidelityStatus);
        if (
            fidelityStatus !== null &&
            !RDS_FIDELITY_STATUS_VALUES.has(fidelityStatus)
        ) {
            throw new BadRequestException(
                `Invalid fidelity status filter: ${fidelityStatus}`,
            );
        }
        const scene =
            normalizeOptionalText(filters.scene)?.toLowerCase() ?? null;
        const task = normalizeOptionalText(filters.task)?.toLowerCase() ?? null;

        const project = await this.projectRepository.findOneOrFail({
            where: { uuid: projectUuid },
        });

        const datasets = await this.datasetRepository.find({
            where: { project: { uuid: project.uuid } },
            relations: ['cleaningResults', 'episodes'],
        });

        const grade = await this.resolveAuthorizationGrade(
            project,
            filters.grade,
            filters.actorUuid ?? '',
            `${projectUuid}/datasets`,
        );
        if (
            grade !== null &&
            source !== null &&
            source !== GRADE_SOURCE[grade]
        ) {
            const reason = `source filter ${source} is outside project grade ${grade}`;
            await this.dataSource.getRepository(RdsAccessAuditEntity).save({
                projectUuid: project.uuid,
                actorUuid: filters.actorUuid ?? '',
                scope: `${projectUuid}/datasets`,
                requestedGrade: grade,
                source,
                reason,
            });
            throw new ForbiddenException(reason);
        }

        const filtered = datasets.filter((dataset) => {
            if (
                source !== null &&
                grade === null &&
                readOrigin(dataset.origin) !== source
            ) {
                return false;
            }
            if (
                scene !== null &&
                (dataset.scene ?? '').trim().toLowerCase() !== scene
            ) {
                return false;
            }
            if (task !== null) {
                const { allowedEpisodes } = this.datasetEpisodeSelection(
                    dataset,
                    grade,
                );
                const hasTask = allowedEpisodes.some((episode) =>
                    (episode.tasks ?? []).some(
                        (candidate) =>
                            typeof candidate === 'string' &&
                            candidate.toLowerCase().includes(task),
                    ),
                );
                if (!hasTask) {
                    return false;
                }
            }
            if (fidelityStatus !== null) {
                const { allowedEpisodes } = this.datasetEpisodeSelection(
                    dataset,
                    grade,
                );
                const fidelityByEpisode = new Map(
                    (dataset.cleaningResults ?? []).map((result) => [
                        result.episodeIndex,
                        result.fidelityStatus ?? 'unrecorded',
                    ]),
                );
                if (
                    !allowedEpisodes.some(
                        (episode) =>
                            (fidelityByEpisode.get(episode.episodeIndex) ??
                                'unrecorded') === fidelityStatus,
                    )
                ) {
                    return false;
                }
            }
            return true;
        });

        return filtered.map((dataset) => {
            const summary = datasetEntityToSummary(dataset);
            const { allowedEpisodes, excludedCount } =
                this.datasetEpisodeSelection(dataset, grade);
            const allowedIndexes = new Set(
                allowedEpisodes.map((episode) => episode.episodeIndex),
            );
            const allowedCleaningResults = (
                dataset.cleaningResults ?? []
            ).filter((cleaning) => allowedIndexes.has(cleaning.episodeIndex));
            return grade === null
                ? summary
                : {
                      ...summary,
                      totalEpisodes: allowedEpisodes.length,
                      totalFrames: allowedEpisodes.reduce(
                          (total, episode) => total + episode.length,
                          0,
                      ),
                      passedCount: allowedCleaningResults.filter(
                          (result) => result.status === 'passed',
                      ).length,
                      reviewCount: allowedCleaningResults.filter(
                          (result) => result.status === 'review',
                      ).length,
                      excludedCount: allowedCleaningResults.filter(
                          (result) => result.status === 'excluded',
                      ).length,
                      unscoredCount: allowedCleaningResults.filter(
                          (result) => result.status === 'unscored',
                      ).length,
                      totalCost:
                          dataset.totalCost === null
                              ? null
                              : calculateTotalCost(allowedCleaningResults),
                      authorizationGrade: grade,
                      excludedEpisodeCount: excludedCount,
                  };
        });
    }

    /** 获取数据集详情（含 episodes 和结果） */
    async getDataset(
        uuid: string,
        requestedGrade?: string,
        actorUuid = '',
    ): Promise<RdsDatasetDto> {
        const dataset = await this.datasetRepository.findOne({
            where: { uuid },
            relations: [
                'project',
                'episodes',
                'cleaningResults',
                'filterResults',
            ],
        });
        if (!dataset) {
            throw new NotFoundException(`数据集 ${uuid} 未找到`);
        }
        const grade = await this.resolveAuthorizationGrade(
            dataset.project,
            requestedGrade,
            actorUuid,
            uuid,
        );
        const { allowedEpisodes, excludedCount } = this.datasetEpisodeSelection(
            dataset,
            grade,
        );
        const allowedIndexes = new Set(
            allowedEpisodes.map((episode) => episode.episodeIndex),
        );
        const result = datasetEntityToDto(dataset);
        if (grade === null) {
            return result;
        }
        return {
            ...result,
            totalEpisodes: allowedEpisodes.length,
            totalFrames: allowedEpisodes.reduce(
                (total, episode) => total + episode.length,
                0,
            ),
            episodes: result.episodes?.filter((episode) =>
                allowedIndexes.has(episode.episodeIndex),
            ),
            cleaningResults: result.cleaningResults?.filter((cleaning) =>
                allowedIndexes.has(cleaning.episodeIndex),
            ),
            filterResults: result.filterResults?.filter((filter) =>
                allowedIndexes.has(filter.episodeIndex),
            ),
            totalCost:
                result.totalCost === null
                    ? null
                    : calculateTotalCost(
                          (dataset.cleaningResults ?? []).filter((cleaning) =>
                              allowedIndexes.has(cleaning.episodeIndex),
                          ),
                      ),
            authorizationGrade: grade,
            excludedEpisodeCount: excludedCount,
        };
    }

    async getDatasetProvenance(
        uuid: string,
        filters: RdsProvenanceFilters = {},
    ): Promise<RdsDatasetProvenanceResult> {
        const source = normalizeOptionalText(filters.source);
        const fidelityStatus = normalizeOptionalText(filters.fidelityStatus);
        if (source && !RDS_SOURCE_VALUES.has(source)) {
            throw new BadRequestException(`Invalid source filter: ${source}`);
        }
        if (fidelityStatus && !RDS_FIDELITY_STATUS_VALUES.has(fidelityStatus)) {
            throw new BadRequestException(
                `Invalid fidelity status filter: ${fidelityStatus}`,
            );
        }
        const dataset = await this.datasetRepository.findOne({
            where: { uuid },
            relations: ['project', 'episodes', 'cleaningResults'],
        });
        if (!dataset) {
            throw new NotFoundException(`数据集 ${uuid} 未找到`);
        }
        const grade = await this.resolveAuthorizationGrade(
            dataset.project,
            filters.grade,
            filters.actorUuid ?? '',
            uuid,
        );
        if (grade !== null && source && source !== GRADE_SOURCE[grade]) {
            const reason = `source filter ${source} is outside project grade ${grade}`;
            await this.dataSource.getRepository(RdsAccessAuditEntity).save({
                projectUuid: dataset.project.uuid,
                actorUuid: filters.actorUuid ?? '',
                scope: uuid,
                requestedGrade: grade,
                source,
                reason,
            });
            throw new ForbiddenException(reason);
        }
        const cleaningByIndex = new Map(
            (dataset.cleaningResults ?? []).map((result) => [
                result.episodeIndex,
                result,
            ]),
        );
        const allEpisodes = (dataset.episodes ?? []).map(
            (episode): RdsEpisodeProvenanceResult => {
                const cleaning = cleaningByIndex.get(episode.episodeIndex);
                const origin = readOrigin(cleaning?.origin ?? episode.origin);
                const status =
                    cleaning?.fidelityStatus === 'recorded' ||
                    cleaning?.fidelityStatus === 'unavailable' ||
                    cleaning?.fidelityStatus === 'unverified'
                        ? cleaning.fidelityStatus
                        : 'unrecorded';
                const document = cleaning?.provenanceDocument;
                const signals = Array.isArray(document?.signals)
                    ? document.signals.flatMap((entry) => {
                          if (
                              typeof entry !== 'object' ||
                              entry === null ||
                              !('signal' in entry) ||
                              !('derivation' in entry) ||
                              typeof entry.signal !== 'string' ||
                              typeof entry.derivation !== 'string'
                          ) {
                              return [];
                          }
                          return [
                              {
                                  signal: entry.signal,
                                  source: origin,
                                  derivation: entry.derivation,
                                  reference: cleaning?.provenanceRef ?? null,
                              },
                          ];
                      })
                    : [];
                return {
                    episodeIndex: episode.episodeIndex,
                    origin,
                    provenanceRef:
                        cleaning?.provenanceRef ??
                        episode.provenanceRef ??
                        null,
                    provenanceSha256:
                        cleaning?.provenanceSha256 ??
                        episode.provenanceSha256 ??
                        null,
                    fidelityValue: cleaning?.fidelityValue ?? null,
                    fidelityStatus: status,
                    fidelityReason: cleaning?.fidelityReason ?? null,
                    provenanceStatus:
                        signals.length > 0 ? 'recorded' : 'unclassified',
                    signals,
                };
            },
        );
        const allowedSource = grade === null ? null : GRADE_SOURCE[grade];
        const gradeEpisodes = allEpisodes.filter(
            (episode) =>
                allowedSource === null || episode.origin === allowedSource,
        );
        const episodes = gradeEpisodes.filter(
            (episode) =>
                (!source || episode.origin === source) &&
                (!fidelityStatus || episode.fidelityStatus === fidelityStatus),
        );
        return {
            projectUuid: dataset.project.uuid,
            datasetUuid: dataset.uuid,
            authorizationGrade: grade,
            excludedEpisodeCount:
                (dataset.episodes ?? []).length - gradeEpisodes.length,
            episodes,
        };
    }

    /** 删除数据集 */
    async deleteDataset(uuid: string): Promise<void> {
        const result = await this.datasetRepository.softDelete(uuid);
        if (result.affected === 0) {
            throw new NotFoundException(`数据集 ${uuid} 未找到`);
        }
    }

    /** 获取清洗摘要 */
    async getCleaningSummary(
        datasetUuid: string,
        requestedGrade?: string,
        actorUuid = '',
    ): Promise<RdsCleaningSummaryDto> {
        const dataset = await this.datasetRepository.findOne({
            where: { uuid: datasetUuid },
            relations: ['project', 'episodes', 'cleaningResults'],
        });
        if (!dataset) {
            throw new NotFoundException(`数据集 ${datasetUuid} 未找到`);
        }
        const grade = await this.resolveAuthorizationGrade(
            dataset.project,
            requestedGrade,
            actorUuid,
            datasetUuid,
        );
        const { allowedEpisodes, excludedCount } = this.datasetEpisodeSelection(
            dataset,
            grade,
        );
        const allowedIndexes = new Set(
            allowedEpisodes.map((episode) => episode.episodeIndex),
        );
        const results = (dataset.cleaningResults ?? [])
            .filter(
                (result) =>
                    grade === null || allowedIndexes.has(result.episodeIndex),
            )
            .map((result) => cleaningResultEntityToDto(result));
        const scored = results.filter(
            (r): r is RdsCleaningResultDto & { score: number } =>
                r.score !== null,
        );
        const averageScore =
            scored.length > 0
                ? scored.reduce((sum, r) => sum + r.score, 0) / scored.length
                : 0;

        return {
            total: results.length,
            passedCount: results.filter((r) => r.status === 'passed').length,
            reviewCount: results.filter((r) => r.status === 'review').length,
            excludedCount: results.filter((r) => r.status === 'excluded')
                .length,
            unscoredCount: results.filter((r) => r.status === 'unscored')
                .length,
            averageScore,
            scorerVersion: results[0]?.scorerVersion ?? '',
            results,
            ...(grade === null
                ? {}
                : {
                      authorizationGrade: grade,
                      excludedEpisodeCount: excludedCount,
                  }),
        };
    }

    /** 保存过滤结果 */
    async saveFilterResults(
        datasetUuid: string,
        results: CreateRdsFilterResultDto[],
    ): Promise<RdsFilterResultDto[]> {
        const dataset = await this.datasetRepository.findOneOrFail({
            where: { uuid: datasetUuid },
        });

        return this.dataSource.transaction(async (manager) => {
            await manager.delete(RdsFilterResultEntity, {
                dataset: { uuid: datasetUuid },
            });
            const entities = results.map((r) =>
                manager.create(RdsFilterResultEntity, {
                    episodeIndex: r.episodeIndex,
                    stageId: r.stageId,
                    count: r.count,
                    skippedReason: r.skippedReason ?? '',
                    findings: r.findings ?? null,
                    dataset,
                }),
            );
            const saved = await manager.save(RdsFilterResultEntity, entities);
            return saved.map((result) => filterResultEntityToDto(result));
        });
    }

    /** 获取过滤结果 */
    async getFilterResults(
        datasetUuid: string,
        requestedGrade?: string,
        actorUuid = '',
    ): Promise<RdsFilterResultDto[]> {
        const dataset = await this.datasetRepository.findOne({
            where: { uuid: datasetUuid },
            relations: ['project', 'episodes', 'cleaningResults'],
        });
        if (!dataset) {
            throw new NotFoundException(`数据集 ${datasetUuid} 未找到`);
        }
        const grade = await this.resolveAuthorizationGrade(
            dataset.project,
            requestedGrade,
            actorUuid,
            datasetUuid,
        );
        const allowedIndexes = new Set(
            this.datasetEpisodeSelection(dataset, grade).allowedEpisodes.map(
                (episode) => episode.episodeIndex,
            ),
        );
        const results = await this.filterResultRepository.find({
            where: { dataset: { uuid: datasetUuid } },
        });

        return results
            .filter(
                (result) =>
                    grade === null || allowedIndexes.has(result.episodeIndex),
            )
            .map((result) => filterResultEntityToDto(result));
    }
}

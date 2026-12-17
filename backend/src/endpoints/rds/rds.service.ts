import {
    CleaningStatus,
    RdsCleaningResultEntity,
    RdsDatasetEntity,
    RdsEpisodeEntity,
    RdsFilterResultEntity,
    ProjectEntity,
} from '@rslstudio/backend-common';
// RDS service: handles dataset metadata, cleaning & filter result persistence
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
    validateRdsOriginDeclaration,
} from '@rslstudio/api-dto';
import {
    BadRequestException,
    Injectable,
    NotFoundException,
} from '@nestjs/common';
import { InjectRepository } from '@nestjs/typeorm';
import { DataSource, Repository } from 'typeorm';

interface OriginDeclaration {
    origin?: 'real' | 'synthetic' | 'mixed' | 'unclassified' | null;
    provenanceRef?: string | null;
    provenanceSha256?: string | null;
}

export interface RdsDatasetFilters {
    source?: string | null;
    scene?: string | null;
    task?: string | null;
}

const RDS_SOURCE_VALUES: ReadonlySet<string> = new Set([
    'real',
    'synthetic',
    'mixed',
    'unclassified',
]);

function normalizeOptionalText(value: string | null | undefined): string | null {
    if (typeof value !== 'string') {
        return null;
    }
    const trimmed = value.trim();
    return trimmed.length > 0 ? trimmed : null;
}

/** Legacy rows have no stored origin and are exposed as unclassified on reads. */
function readOrigin(origin: string | null | undefined): 'real' | 'synthetic' | 'mixed' | 'unclassified' {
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
        throw new BadRequestException(`Invalid cleaning status for ${label}: ${status}`);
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

function calculateTotalCost(results: RdsCleaningResultEntity[]): number {
    const sum = results.reduce((total, result) => {
        const cost = result.cost as { cost?: number | null } | null | undefined;
        return total + (cost?.cost ?? 0);
    }, 0);
    return Number(sum.toFixed(8));
}

/** Validate only declarations actually supplied at the RDS ingestion boundary. */
function assertValidOriginDeclaration(label: string, declaration: OriginDeclaration | undefined | null): void {
    if (!declaration) {
        return;
    }
    const supplied = declaration.origin !== undefined ||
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

function assertRequiredOriginDeclaration(label: string, declaration: OriginDeclaration | undefined | null): void {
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
        videoKeys: entity.videoKeys,
        features: entity.features,
        totalCost: entity.totalCost ?? null,
        episodes: entity.episodes?.map((episode) => episodeEntityToDto(episode)),
        cleaningResults: entity.cleaningResults?.map((result) => cleaningResultEntityToDto(result)),
        filterResults: entity.filterResults?.map((result) => filterResultEntityToDto(result)),
    };
}

function datasetEntityToSummary(entity: RdsDatasetEntity): RdsDatasetSummaryDto {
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
            entity.subtasks?.filter((item) => item.view !== 'label-timeline-summary') ?? null,
        dataFile: entity.dataFile,
        origin: readOrigin(entity.origin),
        provenanceRef: entity.provenanceRef ?? null,
        provenanceSha256: entity.provenanceSha256 ?? null,
        videoFiles: entity.videoFiles,
    };
}

function cleaningResultEntityToDto(entity: RdsCleaningResultEntity): RdsCleaningResultDto {
    return {
        uuid: entity.uuid,
        episodeIndex: entity.episodeIndex,
        score: entity.score,
        status: entity.status,
        source: entity.source,
        perAttributeScores: entity.perAttributeScores,
        findings: entity.findings,
        reviewNote: entity.reviewNote,
        reviewTrace: entity.reviewTrace ?? null,
        cost: (entity.cost as RdsCleaningResultDto['cost']) ?? null,
        scorerVersion: entity.scorerVersion,
    };
}

function filterResultEntityToDto(entity: RdsFilterResultEntity): RdsFilterResultDto {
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

    /** 保存完整的结构化处理结果（RDS Python 回写） */
    async saveResults(datasetUuid: string, dto: SaveRdsResultsDto): Promise<RdsDatasetDto> {
        assertValidOriginDeclaration('dataset', dto.dataset);
        for (const [index, episode] of dto.episodes.entries()) {
            assertRequiredOriginDeclaration(`episodes[${String(index)}]`, episode);
        }
        const cleaningResults = dto.cleaningResults ?? [];
        for (const [index, result] of cleaningResults.entries()) {
            assertMatchingCostEpisodeIndex(
                result,
                `cleaningResults[${String(index)}]`,
            );
        }
        return this.dataSource.transaction(async (manager) => {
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
                dataset.provenanceSha256 = dto.dataset.provenanceSha256 ?? null;
            }
            if (dto.dataset.scene !== undefined) {
                dataset.scene = normalizeOptionalText(dto.dataset.scene);
            }
            if (dto.dataset.taskVersion !== undefined) {
                dataset.taskVersion = normalizeOptionalText(dto.dataset.taskVersion);
            }
            if (dto.dataset.generatorVersion !== undefined) {
                dataset.generatorVersion = normalizeOptionalText(dto.dataset.generatorVersion);
            }

            // 保存 Episodes
            if (dto.episodes.length > 0) {
                await manager.delete(RdsEpisodeEntity, { dataset: { uuid: datasetUuid } });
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
            await manager.delete(RdsCleaningResultEntity, { dataset: { uuid: datasetUuid } });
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
                entity.perAttributeScores = result.perAttributeScores ?? null;
                entity.findings = result.findings ?? null;
                entity.reviewNote = result.reviewNote ?? null;
                entity.reviewTrace = result.reviewTrace ?? null;
                entity.cost = result.cost ?? null;
                entity.scorerVersion = result.scorerVersion;
                return entity;
            });
            const savedResults =
                resultEntities.length > 0
                    ? await manager.save(RdsCleaningResultEntity, resultEntities)
                    : [];
            dataset.totalCost = calculateTotalCost(savedResults);
            await manager.save(RdsDatasetEntity, dataset);

            // 保存过滤结果
            if (dto.filterResults.length > 0) {
                await manager.delete(RdsFilterResultEntity, { dataset: { uuid: datasetUuid } });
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
        }).then((entity) => datasetEntityToDto(entity));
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
        const scene = normalizeOptionalText(filters.scene)?.toLowerCase() ?? null;
        const task = normalizeOptionalText(filters.task)?.toLowerCase() ?? null;

        const project = await this.projectRepository.findOneOrFail({
            where: { uuid: projectUuid },
        });

        const datasets = await this.datasetRepository.find({
            where: { project: { uuid: project.uuid } },
            relations: ['cleaningResults', 'episodes'],
        });

        const filtered = datasets.filter((dataset) => {
            if (source !== null && readOrigin(dataset.origin) !== source) {
                return false;
            }
            if (scene !== null && (dataset.scene ?? '').trim().toLowerCase() !== scene) {
                return false;
            }
            if (task !== null) {
                const hasTask = (dataset.episodes ?? []).some((episode) =>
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
            return true;
        });

        return filtered.map((dataset) => datasetEntityToSummary(dataset));
    }

    /** 获取数据集详情（含 episodes 和结果） */
    async getDataset(uuid: string): Promise<RdsDatasetDto> {
        const dataset = await this.datasetRepository.findOneOrFail({
            where: { uuid },
            relations: ['episodes', 'cleaningResults', 'filterResults'],
        });

        return datasetEntityToDto(dataset);
    }

    /** 删除数据集 */
    async deleteDataset(uuid: string): Promise<void> {
        const result = await this.datasetRepository.softDelete(uuid);
        if (result.affected === 0) {
            throw new NotFoundException(`数据集 ${uuid} 未找到`);
        }
    }

    /** 获取清洗摘要 */
    async getCleaningSummary(datasetUuid: string): Promise<RdsCleaningSummaryDto> {
        const dataset = await this.datasetRepository.findOneOrFail({
            where: { uuid: datasetUuid },
            relations: ['cleaningResults'],
        });

        const results = (dataset.cleaningResults ?? []).map((result) =>
            cleaningResultEntityToDto(result),
        );
        const scored = results.filter(
            (r): r is RdsCleaningResultDto & { score: number } => r.score !== null,
        );
        const averageScore =
            scored.length > 0
                ? scored.reduce((sum, r) => sum + r.score, 0) / scored.length
                : 0;

        return {
            total: results.length,
            passedCount: results.filter((r) => r.status === 'passed').length,
            reviewCount: results.filter((r) => r.status === 'review').length,
            excludedCount: results.filter((r) => r.status === 'excluded').length,
            unscoredCount: results.filter((r) => r.status === 'unscored').length,
            averageScore,
            scorerVersion: results[0]?.scorerVersion ?? '',
            results,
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
            await manager.delete(RdsFilterResultEntity, { dataset: { uuid: datasetUuid } });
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
    async getFilterResults(datasetUuid: string): Promise<RdsFilterResultDto[]> {
        const results = await this.filterResultRepository.find({
            where: { dataset: { uuid: datasetUuid } },
        });

        return results.map((result) => filterResultEntityToDto(result));
    }
}

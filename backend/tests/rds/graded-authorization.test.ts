import { ForbiddenException } from '@nestjs/common';
import {
    RdsAccessAuditEntity,
    RdsDatasetEntity,
} from '@rslstudio/backend-common';
import { RdsService } from '../../src/endpoints/rds/rds.service';

function fixture(grade: 'real_only' | 'synthetic_only' = 'real_only') {
    const project: { uuid: string; rdsAuthorizationGrade: string | null } = {
        uuid: 'project-uuid',
        rdsAuthorizationGrade: grade,
    };
    const dataset = {
        uuid: 'dataset-uuid',
        project,
        name: 'mixed-sample',
        format: 'lerobot',
        version: '1.0',
        totalEpisodes: 2,
        totalFrames: 30,
        fps: 10,
        robotType: 'arm',
        origin: 'mixed',
        totalCost: 3,
        episodes: [
            { uuid: 'ep-real', episodeIndex: 0, origin: 'real', length: 10 },
            {
                uuid: 'ep-synthetic',
                episodeIndex: 1,
                origin: 'synthetic',
                length: 20,
            },
        ],
        cleaningResults: [
            {
                uuid: 'clean-real',
                episodeIndex: 0,
                origin: 'real',
                status: 'passed',
                cost: { cost: 1 },
            },
            {
                uuid: 'clean-synthetic',
                episodeIndex: 1,
                origin: 'synthetic',
                status: 'excluded',
                cost: { cost: 2 },
            },
        ],
        filterResults: [],
        createdAt: new Date('2026-01-01T00:00:00Z'),
        updatedAt: new Date('2026-01-01T00:00:00Z'),
    } as unknown as RdsDatasetEntity;
    const datasetRepository = {
        find: jest.fn(async () => [dataset]),
        findOne: jest.fn(async () => dataset),
    };
    const projectRepository = {
        findOneOrFail: jest.fn(async () => project),
        update: jest.fn(
            async (_where: unknown, update: Partial<typeof project>) => {
                Object.assign(project, update);
                return { affected: 1 };
            },
        ),
    };
    const auditRepository = { save: jest.fn(async (entry) => entry) };
    const dataSource = {
        getRepository: jest.fn((entity: unknown) => {
            if (entity === RdsAccessAuditEntity) {
                return auditRepository;
            }
            return {};
        }),
    };
    const service = new RdsService(
        datasetRepository as any,
        {} as any,
        projectRepository as any,
        dataSource as any,
    );
    return { service, dataset, projectRepository, auditRepository };
}

describe('RDS graded authorization', () => {
    test('synchronizes a changed project grade before applying it', async () => {
        const { service, projectRepository } = fixture();

        await service.setProjectAuthorizationGrade(
            'project-uuid',
            'synthetic_only',
        );
        expect(projectRepository.update).toHaveBeenCalledWith(
            { uuid: 'project-uuid' },
            { rdsAuthorizationGrade: 'synthetic_only' },
        );

        const dataset = await service.getDataset(
            'dataset-uuid',
            undefined,
            'user-uuid',
        );
        expect(
            dataset.episodes?.map((episode) => episode.episodeIndex),
        ).toEqual([1]);
        expect(dataset.totalFrames).toBe(20);
        expect(dataset.totalCost).toBe(2);
        expect(dataset.excludedEpisodeCount).toBe(1);
    });

    test('real-only query and provenance results match RDS source classification', async () => {
        const { service } = fixture();
        const [summary] = await service.getDatasetsByProject('project-uuid', {
            actorUuid: 'user-uuid',
        });
        const provenance = await service.getDatasetProvenance('dataset-uuid', {
            actorUuid: 'user-uuid',
        });

        expect(summary).toMatchObject({
            totalEpisodes: 1,
            totalFrames: 10,
            passedCount: 1,
            excludedCount: 0,
            totalCost: 1,
            authorizationGrade: 'real_only',
            excludedEpisodeCount: 1,
        });
        expect(
            provenance.episodes.map((episode) => episode.episodeIndex),
        ).toEqual([0]);
        expect(provenance.excludedEpisodeCount).toBe(1);
    });

    test('refuses a conflicting grade and records actor, scope, grade and reason', async () => {
        const { service, auditRepository } = fixture();

        await expect(
            service.getDataset('dataset-uuid', 'synthetic_only', 'user-uuid'),
        ).rejects.toBeInstanceOf(ForbiddenException);

        expect(auditRepository.save).toHaveBeenCalledWith(
            expect.objectContaining({
                projectUuid: 'project-uuid',
                actorUuid: 'user-uuid',
                scope: 'dataset-uuid',
                requestedGrade: 'synthetic_only',
                reason: expect.stringContaining('does not match project grade'),
            }),
        );
    });

    test('synthetic-only returns only synthetic episodes', async () => {
        const { service } = fixture('synthetic_only');

        const dataset = await service.getDataset(
            'dataset-uuid',
            undefined,
            'user-uuid',
        );

        expect(
            dataset.episodes?.map((episode) => episode.episodeIndex),
        ).toEqual([1]);
        expect(dataset.totalFrames).toBe(20);
        expect(dataset.excludedEpisodeCount).toBe(1);
    });

    test('refuses a source filter that crosses the synchronized project grade', async () => {
        const { service, auditRepository } = fixture();

        await expect(
            service.getDatasetsByProject('project-uuid', {
                source: 'synthetic',
                actorUuid: 'user-uuid',
            }),
        ).rejects.toBeInstanceOf(ForbiddenException);

        expect(auditRepository.save).toHaveBeenCalledWith(
            expect.objectContaining({
                requestedGrade: 'real_only',
                source: 'synthetic',
            }),
        );
    });

    test('fidelity filter keeps datasets with an allowed episode in that state', async () => {
        const { service, dataset } = fixture();
        dataset.cleaningResults![0]!.fidelityStatus = 'recorded';
        dataset.cleaningResults![1]!.fidelityStatus = 'unrecorded';

        const recorded = await service.getDatasetsByProject('project-uuid', {
            fidelityStatus: 'recorded',
            actorUuid: 'user-uuid',
        });
        const unavailable = await service.getDatasetsByProject('project-uuid', {
            fidelityStatus: 'unrecorded',
            actorUuid: 'user-uuid',
        });

        expect(recorded).toHaveLength(1);
        expect(unavailable).toHaveLength(0);
    });
});

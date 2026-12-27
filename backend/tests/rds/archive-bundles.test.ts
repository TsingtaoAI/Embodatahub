import {
    ConflictException,
    ForbiddenException,
    NotFoundException,
} from '@nestjs/common';
import {
    RdsAccessAuditEntity,
    RdsDatasetEntity,
} from '@rslstudio/backend-common';
import { RdsService } from '../../src/endpoints/rds/rds.service';

const datasetUuid = '11111111-1111-4111-8111-111111111111';
const projectUuid = '22222222-2222-4222-8222-222222222222';

function setup(origin: 'real' | 'synthetic' = 'real') {
    const dataset = {
        uuid: datasetUuid,
        rdsProjectId: 'rds-project-1',
        project: { uuid: projectUuid, rdsAuthorizationGrade: 'real_only' },
        episodes: [{ episodeIndex: 7, origin }],
        cleaningResults: [],
    } as unknown as RdsDatasetEntity;
    const datasetRepository = {
        findOne: jest.fn(async () => dataset),
    };
    const auditRepository = { save: jest.fn(async (record) => record) };
    const dataSource = {
        getRepository: jest.fn((entity: unknown) =>
            entity === RdsAccessAuditEntity ? auditRepository : {},
        ),
    };
    const service = new RdsService(
        datasetRepository as any,
        {} as any,
        {} as any,
        dataSource as any,
    );
    return { service, auditRepository };
}

describe('RDS archive bundle download', () => {
    afterEach(() => jest.restoreAllMocks());

    test('downloads an authorized complete bundle and audits the artifact', async () => {
        const { service, auditRepository } = setup();
        jest.spyOn(global, 'fetch').mockResolvedValue(
            new Response(new Uint8Array([80, 75, 3, 4]), { status: 200 }),
        );

        const result = await service.downloadArchiveBundle(
            `${datasetUuid}~7`,
            'session=token',
            'actor-1',
        );

        expect(result.filename).toBe('archive-bundle-7.zip');
        expect(result.content).toEqual(Buffer.from([80, 75, 3, 4]));
        expect(auditRepository.save).toHaveBeenCalledWith(
            expect.objectContaining({
                projectUuid,
                actorUuid: 'actor-1',
                scope: 'archive_bundle_download',
                outcome: 'downloaded',
                bundleId: `${datasetUuid}~7`,
            }),
        );
    });

    test('rejects episodes outside the project authorization grade and audits the refusal', async () => {
        const { service, auditRepository } = setup('synthetic');
        const fetchMock = jest.spyOn(global, 'fetch');

        await expect(
            service.downloadArchiveBundle(`${datasetUuid}~7`, '', 'actor-1'),
        ).rejects.toBeInstanceOf(ForbiddenException);
        expect(fetchMock).not.toHaveBeenCalled();
        expect(auditRepository.save).toHaveBeenCalledWith(
            expect.objectContaining({
                projectUuid,
                actorUuid: 'actor-1',
                scope: 'archive_bundle_download',
                outcome: 'refused',
                requestedGrade: 'real_only',
                bundleId: `${datasetUuid}~7`,
                reason: expect.stringContaining('outside the project authorization grade'),
            }),
        );
    });

    test.each([404, 409])(
        'rejects missing, incomplete, or legacy bundle responses (%i)',
        async (status) => {
            const { service, auditRepository } = setup();
            jest.spyOn(global, 'fetch').mockResolvedValue(
                new Response('bundle unavailable', { status }),
            );

            await expect(
                service.downloadArchiveBundle(`${datasetUuid}~7`, '', 'actor-1'),
            ).rejects.toBeInstanceOf(
                status === 404 ? NotFoundException : ConflictException,
            );
            expect(auditRepository.save).toHaveBeenCalledWith(
                expect.objectContaining({
                    projectUuid,
                    actorUuid: 'actor-1',
                    scope: 'archive_bundle_download',
                    outcome: 'refused',
                    bundleId: `${datasetUuid}~7`,
                }),
            );
        },
    );
});

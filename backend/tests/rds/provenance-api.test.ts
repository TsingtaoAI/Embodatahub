import { ForbiddenException, NotFoundException } from '@nestjs/common';
import { RdsDatasetEntity } from '@rslstudio/backend-common';
import { RdsController } from '../../src/endpoints/rds/rds.controller';
import { RdsService } from '../../src/endpoints/rds/rds.service';

const signalDocument = {
    schema_version: '1.0',
    asset_type: 'episode',
    asset_id: '0',
    source: 'real',
    signals: [
        { signal: 'observation.state', derivation: 'recorded' },
        { signal: 'action', derivation: 'estimated' },
    ],
};

function datasetFixture() {
    return {
        uuid: 'dataset-uuid',
        project: { uuid: 'project-uuid' },
        episodes: [
            {
                episodeIndex: 0,
                origin: 'real',
                provenanceRef: 'provenance/episode.json',
                provenanceSha256: 'a'.repeat(64),
            },
            { episodeIndex: 1, origin: null },
        ],
        cleaningResults: [
            {
                episodeIndex: 0,
                origin: 'real',
                provenanceRef: 'provenance/episode.json',
                provenanceSha256: 'a'.repeat(64),
                provenanceDocument: signalDocument,
                fidelityValue: 0.9,
                fidelityStatus: 'recorded',
                fidelityReason: null,
            },
        ],
    } as unknown as RdsDatasetEntity;
}

function createService(dataset: RdsDatasetEntity | null = datasetFixture()) {
    const datasetRepository = { findOne: jest.fn(async () => dataset) };
    const service = new RdsService(
        datasetRepository as any,
        {} as any,
        {} as any,
        {} as any,
    );
    return { service, datasetRepository };
}

describe('RDS dataset provenance API', () => {
    test('returns per-signal provenance and filters by source and fidelity status', async () => {
        const { service } = createService();

        const result = await service.getDatasetProvenance('dataset-uuid', {
            source: 'real',
            fidelityStatus: 'recorded',
        });

        expect(result.episodes).toHaveLength(1);
        expect(result.episodes[0]).toMatchObject({
            episodeIndex: 0,
            origin: 'real',
            fidelityStatus: 'recorded',
            provenanceStatus: 'recorded',
            signals: [
                {
                    signal: 'observation.state',
                    source: 'real',
                    derivation: 'recorded',
                    reference: 'provenance/episode.json',
                },
                {
                    signal: 'action',
                    source: 'real',
                    derivation: 'estimated',
                    reference: 'provenance/episode.json',
                },
            ],
        });

        const filtered = await service.getDatasetProvenance('dataset-uuid', {
            source: 'synthetic',
        });
        expect(filtered.episodes).toEqual([]);
    });

    test('returns legacy episodes as unclassified and unrecorded', async () => {
        const { service } = createService();

        const result = await service.getDatasetProvenance('dataset-uuid');

        expect(result.episodes[1]).toMatchObject({
            episodeIndex: 1,
            origin: 'unclassified',
            provenanceStatus: 'unclassified',
            fidelityStatus: 'unrecorded',
            signals: [],
        });
    });

    test('keeps recorded fidelity without signal provenance unclassified', async () => {
        const dataset = datasetFixture();
        dataset.cleaningResults![0]!.provenanceDocument = null;
        const { service } = createService(dataset);

        const result = await service.getDatasetProvenance('dataset-uuid');

        expect(result.episodes[0]).toMatchObject({
            episodeIndex: 0,
            provenanceRef: 'provenance/episode.json',
            provenanceStatus: 'unclassified',
            fidelityStatus: 'recorded',
            signals: [],
        });
    });

    test('returns 404 for an unknown dataset and rejects invalid filters', async () => {
        const missing = createService(null);
        await expect(
            missing.service.getDatasetProvenance('missing'),
        ).rejects.toBeInstanceOf(NotFoundException);
        await expect(
            missing.service.getDatasetProjectUuid('missing'),
        ).rejects.toBeInstanceOf(NotFoundException);

        const { service } = createService();
        await expect(
            service.getDatasetProvenance('dataset-uuid', { source: 'guessed' }),
        ).rejects.toThrow('Invalid source filter: guessed');
    });

    test('returns 403 when the user cannot read the owning project', async () => {
        const { service } = createService();
        const projectGuardService = {
            canAccessProject: jest.fn(async () => false),
        };
        const controller = new RdsController(
            service,
            projectGuardService as any,
        );

        await expect(
            controller.getDatasetProvenance(
                'dataset-uuid',
                undefined,
                undefined,
                undefined,
                { user: { user: {} } } as any,
            ),
        ).rejects.toBeInstanceOf(ForbiddenException);
        expect(projectGuardService.canAccessProject).toHaveBeenCalledWith(
            {},
            'project-uuid',
        );
    });
});

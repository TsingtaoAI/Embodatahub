import { RdsDatasetEntity } from '@rslstudio/backend-common';
import { RdsService } from '../../src/endpoints/rds/rds.service';

const projectUuid = '22222222-2222-4222-8222-222222222222';

function serviceWithDataset(dataset: RdsDatasetEntity) {
    const projectRepository = {
        findOneOrFail: jest.fn(async () => dataset.project),
    };
    const datasetRepository = {
        find: jest.fn(async () => [dataset]),
    };
    return new RdsService(
        datasetRepository as any,
        {} as any,
        projectRepository as any,
        {} as any,
    );
}

function datasetFixture(
    costs: Array<{ episodeIndex: number; cost?: number; costSource?: string }>,
) {
    return {
        uuid: '11111111-1111-4111-8111-111111111111',
        rdsProjectId: 'rds-project-1',
        project: { uuid: projectUuid, rdsAuthorizationGrade: null },
        episodes: [0, 1, 2].map((episodeIndex) => ({
            episodeIndex,
            origin: 'real',
        })),
        cleaningResults: costs.map((entry) => ({
            episodeIndex: entry.episodeIndex,
            cost: entry.cost === undefined ? null : entry,
        })),
    } as unknown as RdsDatasetEntity;
}

describe('RDS project cost report', () => {
    afterEach(() => jest.restoreAllMocks());

    test('reports measured, estimated, unrecorded totals and budget events', async () => {
        const service = serviceWithDataset(
            datasetFixture([
                { episodeIndex: 0, cost: 0.2, costSource: 'measured' },
                { episodeIndex: 1, cost: 0.3, costSource: 'estimated' },
                { episodeIndex: 2 },
            ]),
        );
        const events = [
            { event: 'paused', estimate: 1, budget: 0.5, at: '2026-01-01T00:00:00Z' },
            { event: 'continued', estimate: 1, actor: { uuid: 'actor-1' } },
        ];
        const fetchMock = jest.spyOn(global, 'fetch').mockResolvedValue(
            new Response(
                JSON.stringify({
                    events,
                    calibration: {
                        status: 'calibrated',
                        calibration_version: 'budget-calibration-v1-test',
                        error_margin: 0.15,
                    },
                }),
                {
                    status: 200,
                    headers: { 'Content-Type': 'application/json' },
                },
            ),
        );

        const report = await service.getProjectCosts(projectUuid, 'session=token');

        expect(report.episodes.map((episode) => episode.costSource)).toEqual([
            'measured',
            'estimated',
            'unrecorded',
        ]);
        expect(report.episodes[2]?.cost).toBeNull();
        expect(report.totals).toEqual({
            projectTotal: 0.5,
            measured: 0.2,
            estimated: 0.3,
            unrecordedCount: 1,
        });
        expect(report.calibrationStatus).toBe('calibrated');
        expect(report.calibrationErrorMargin).toBe(0.15);
        expect(report.budgetEvents).toEqual(events);
        expect(fetchMock).toHaveBeenCalledWith(
            expect.stringContaining('/api/projects/rds-project-1/costs/budget-events'),
            { headers: { Cookie: 'session=token' } },
        );
    });

    test('treats legacy cost rows without a cost entry as unrecorded', async () => {
        const service = serviceWithDataset(datasetFixture([]));
        jest.spyOn(global, 'fetch').mockResolvedValue(
            new Response(JSON.stringify({ events: [] }), { status: 200 }),
        );

        const report = await service.getProjectCosts(projectUuid, '');

        expect(report.calibrationStatus).toBe('uncalibrated');
        expect(report.totals).toEqual({
            projectTotal: 0,
            measured: 0,
            estimated: 0,
            unrecordedCount: 3,
        });
        expect(report.episodes.every((episode) => episode.cost === null)).toBe(true);
    });

    test('treats malformed calibration state as uncalibrated without fabricating a margin', async () => {
        const service = serviceWithDataset(
            datasetFixture([
                { episodeIndex: 0, cost: 0.2, costSource: 'measured' },
            ]),
        );
        jest.spyOn(global, 'fetch').mockResolvedValue(
            new Response(
                JSON.stringify({
                    events: [],
                    calibration: {
                        status: 'calibrated',
                        calibration_version: 'bad',
                        error_margin: null,
                    },
                }),
                { status: 200, headers: { 'Content-Type': 'application/json' } },
            ),
        );

        const report = await service.getProjectCosts(projectUuid, '');

        expect(report.calibrationStatus).toBe('uncalibrated');
        expect(report.calibrationErrorMargin).toBeNull();
    });
});

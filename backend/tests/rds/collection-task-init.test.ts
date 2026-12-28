import { BadRequestException, ForbiddenException } from '@nestjs/common';
import {
    CollectionTaskEntity,
    MissionEntity,
    ProjectEntity,
    RdsDatasetEntity,
} from '@rslstudio/backend-common';
import { AccessGroupRights } from '@rslstudio/shared';
import { RdsController } from '../../src/endpoints/rds/rds.controller';
import { RdsService } from '../../src/endpoints/rds/rds.service';

const USER = { uuid: 'user-uuid' } as any;
const PROJECT = { uuid: 'project-uuid' } as ProjectEntity;

function createService(
    options: {
        existingTask?: Record<string, unknown> | null;
        projectService?: { createForCollectionTask: jest.Mock };
        dataStorage?: any;
    } = {},
) {
    const createdEntities: Record<string, unknown>[] = [];
    const manager = {
        findOneOrFail: jest.fn(async (entity: unknown) =>
            entity === RdsDatasetEntity
                ? (options.existingTask?.dataset ?? {
                      uuid: 'dataset-uuid',
                      status: 'draft',
                  })
                : PROJECT,
        ),
        create: jest.fn(
            (_entity: unknown, value: Record<string, unknown>) => value,
        ),
        save: jest.fn(
            async (entity: unknown, value: Record<string, unknown>) => {
                const uuid = `${createdEntities.length + 1}-uuid`;
                const saved = { ...value, uuid };
                createdEntities.push({ entity, ...saved });
                return saved;
            },
        ),
    };
    const existingTaskRepository = {
        findOne: jest.fn(async () => options.existingTask ?? null),
        save: jest.fn(async (value: unknown) => value),
    };
    const dataSource = {
        getRepository: jest.fn(() => existingTaskRepository),
        transaction: jest.fn(
            async (callback: (tx: typeof manager) => Promise<unknown>) =>
                callback(manager),
        ),
    };
    const service = new RdsService(
        {} as any,
        {} as any,
        {} as any,
        dataSource as any,
        options.projectService as any,
        options.dataStorage as any,
    );
    return { service, dataSource, manager, createdEntities };
}

describe('RDS collection task initialization', () => {
    test('creates mission, task and draft dataset in one transaction for an existing project', async () => {
        const { service, dataSource, createdEntities } = createService();
        const result = await service.initializeCollectionTask(
            {
                name: 'drive session',
                projectUuid: PROJECT.uuid,
                sourceType: 'upload',
                manifest: [
                    { relativePath: 'data/episode-0.parquet', size: 100 },
                ],
            },
            'request-1',
            USER,
        );

        expect(dataSource.transaction).toHaveBeenCalledTimes(1);
        expect(createdEntities.map((entity) => entity.entity)).toEqual([
            CollectionTaskEntity,
            MissionEntity,
            CollectionTaskEntity,
            RdsDatasetEntity,
        ]);
        const dataset = createdEntities.at(-1)!;
        expect(dataset.status).toBe('draft');
        expect(dataset.path).toBeNull();
        expect(dataset.format).toBeNull();
        expect(result).toMatchObject({
            projectUuid: PROJECT.uuid,
            status: 'draft',
            datasetStatus: 'draft',
        });
    });

    test('rejects missing upload manifest before opening a transaction', async () => {
        const { service, dataSource } = createService();
        await expect(
            service.initializeCollectionTask(
                {
                    name: 'drive session',
                    projectUuid: PROJECT.uuid,
                    sourceType: 'upload',
                },
                'request-1',
                USER,
            ),
        ).rejects.toBeInstanceOf(BadRequestException);
        expect(dataSource.transaction).not.toHaveBeenCalled();
    });

    test('creates a new project inside the same transaction', async () => {
        const projectService = {
            createForCollectionTask: jest.fn(async () => PROJECT),
        };
        const { service, dataSource } = createService({ projectService });
        const result = await service.initializeCollectionTask(
            {
                name: 'drive session',
                newProject: { name: 'Highway', description: 'Drive data' },
                sourceType: 'server_path',
                sourceRef: { path: '/srv/data/highway' },
            },
            'request-new-project',
            USER,
        );

        expect(dataSource.transaction).toHaveBeenCalledTimes(1);
        expect(projectService.createForCollectionTask).toHaveBeenCalledWith(
            expect.any(Object),
            'Highway',
            'Drive data',
            USER.uuid,
        );
        expect(result.projectUuid).toBe(PROJECT.uuid);
    });

    test('returns an existing task and dataset for a repeated idempotency key', async () => {
        const existingTask = {
            uuid: 'task-uuid',
            status: 'uploading',
            project: PROJECT,
            archiveMission: { uuid: 'mission-uuid' },
            dataset: { uuid: 'dataset-uuid', status: 'draft' },
        };
        const { service, dataSource } = createService({ existingTask });
        const result = await service.initializeCollectionTask(
            {
                name: 'ignored',
                projectUuid: PROJECT.uuid,
                sourceType: 'server_path',
                sourceRef: { path: '/data' },
            },
            'same-key',
            USER,
        );

        expect(dataSource.transaction).not.toHaveBeenCalled();
        expect(result).toMatchObject({
            taskUuid: 'task-uuid',
            missionUuid: 'mission-uuid',
            datasetUuid: 'dataset-uuid',
            status: 'uploading',
        });
    });

    test('propagates a transaction failure without returning a partially initialized task', async () => {
        const { service, dataSource } = createService();
        (dataSource.transaction as jest.Mock).mockRejectedValueOnce(
            new Error('dataset insert failed'),
        );
        await expect(
            service.initializeCollectionTask(
                {
                    name: 'drive session',
                    projectUuid: PROJECT.uuid,
                    sourceType: 'server_path',
                    sourceRef: { path: '/data' },
                },
                'transaction-failure',
                USER,
            ),
        ).rejects.toThrow('dataset insert failed');
    });

    test('rejects users without project write access before creating a task', async () => {
        const rdsService = { initializeCollectionTask: jest.fn() };
        const projectGuard = {
            canAccessProject: jest.fn(async () => false),
            canCreate: jest.fn(async () => false),
        };
        const controller = new RdsController(
            rdsService as any,
            projectGuard as any,
        );
        await expect(
            controller.initializeCollectionTask(
                {
                    name: 'drive session',
                    projectUuid: PROJECT.uuid,
                    sourceType: 'server_path',
                    sourceRef: { path: '/data' },
                },
                'idempotency-key',
                { user: { user: USER } } as any,
            ),
        ).rejects.toBeInstanceOf(ForbiddenException);
        expect(projectGuard.canAccessProject).toHaveBeenCalledWith(
            USER,
            PROJECT.uuid,
            AccessGroupRights.WRITE,
        );
        expect(rdsService.initializeCollectionTask).not.toHaveBeenCalled();
    });

    test('creates and resumes a persistent multipart upload session', async () => {
        const task = {
            uuid: 'task-uuid',
            creator: USER,
            project: PROJECT,
            sourceRef: { uploadSessionId: 'session-uuid' },
            manifest: {
                files: [
                    {
                        relativePath: 'folder/data.mcap',
                        size: 123,
                        multipartUploadId: 'multipart-1',
                        completedParts: [{ partNumber: 1, etag: 'etag-1' }],
                    },
                ],
            },
            status: 'paused',
        };
        const dataStorage = {
            generateTemporaryCredential: jest.fn(async () => ({
                accessKey: 'temporary-key',
                secretKey: 'temporary-secret',
                sessionToken: 'temporary-token',
            })),
        };
        const { service } = createService({ existingTask: task, dataStorage });
        const result = await service.createCollectionUploadSession(
            task.uuid,
            USER,
        );

        expect(result.uploadSessionId).toBe('session-uuid');
        expect(result.files[0]).toMatchObject({
            relativePath: 'folder/data.mcap',
            objectKey: 'collection-tasks/task-uuid/folder/data.mcap',
            multipartUploadId: 'multipart-1',
            completedParts: [{ partNumber: 1, etag: 'etag-1' }],
        });
        expect(dataStorage.generateTemporaryCredential).toHaveBeenCalledTimes(
            1,
        );
    });

    test('persists uploaded file and byte progress for the same session', async () => {
        const task = {
            uuid: 'task-uuid',
            creator: USER,
            sourceRef: { uploadSessionId: 'session-uuid' },
            manifest: {
                files: [
                    { relativePath: 'data.mcap', size: 200, uploaded: false },
                    { relativePath: 'metadata.json', size: 50, uploaded: true },
                ],
            },
            status: 'uploading',
            progress: 20,
        };
        const { service } = createService({ existingTask: task });
        const result = await service.recordCollectionUploadProgress(
            'task-uuid',
            {
                uploadSessionId: 'session-uuid',
                relativePath: 'data.mcap',
                multipartUploadId: 'multipart-1',
                completedParts: [{ partNumber: 1, etag: 'etag-1' }],
                uploaded: true,
            },
            USER,
        );

        expect(result.progress).toBe(100);
        expect(task.manifest.files[0]).toMatchObject({
            uploaded: true,
            multipartUploadId: 'multipart-1',
        });
    });

    test('finalizes a matching manifest and marks the Draft Dataset ready', async () => {
        const dataset = { uuid: 'dataset-uuid', status: 'draft' };
        const task = {
            uuid: 'task-uuid',
            project: PROJECT,
            archiveMission: { uuid: 'mission-uuid' },
            dataset,
            sourceType: 'upload',
            config: { origin: 'real' },
            status: 'uploading',
            progress: 100,
            manifest: {
                files: [
                    {
                        relativePath: 'data/episode.mcap',
                        size: 123,
                        objectKey:
                            'collection-tasks/task-uuid/data/episode.mcap',
                        uploaded: true,
                    },
                ],
            },
        };
        const dataStorage = {
            listFiles: jest.fn(async () => [
                {
                    name: 'collection-tasks/task-uuid/data/episode.mcap',
                    size: 123,
                },
            ]),
            getFileInfo: jest.fn(async () => ({ size: 123, metaData: {} })),
        };
        const { service } = createService({ existingTask: task, dataStorage });
        const result = await service.finalizeCollectionTask({
            taskUuid: 'task-uuid',
            uploadedFiles: [{ relativePath: 'data/episode.mcap', size: 123 }],
            dataset: {
                path: '/artifacts/task-uuid',
                format: 'mcap',
                version: '1',
                totalEpisodes: 1,
                totalFrames: 10,
                fps: 10,
                robotType: 'robot',
                origin: 'real',
            },
        });

        expect(result.datasetStatus).toBe('ready');
        expect(task.status).toBe('ready');
        expect(dataset).toMatchObject({
            status: 'ready',
            path: '/artifacts/task-uuid',
            format: 'mcap',
            version: '1',
        });
    });

    test('rejects a finalized source declaration that differs from the task', async () => {
        const task = {
            uuid: 'task-uuid',
            project: PROJECT,
            archiveMission: { uuid: 'mission-uuid' },
            dataset: { uuid: 'dataset-uuid', status: 'draft' },
            sourceType: 'upload',
            config: { origin: 'synthetic' },
            status: 'uploading',
            manifest: { files: [] },
        };
        const { service } = createService({
            existingTask: task,
            dataStorage: { listFiles: jest.fn(async () => []) },
        });

        await expect(
            service.finalizeCollectionTask({
                taskUuid: 'task-uuid',
                uploadedFiles: [],
                dataset: {
                    path: '/artifacts/task-uuid',
                    format: 'mcap',
                    version: '1',
                    totalEpisodes: 1,
                    totalFrames: 10,
                    fps: 10,
                    robotType: 'robot',
                    origin: 'real',
                },
            }),
        ).rejects.toThrow(
            'Finalized dataset source does not match the collection task declaration',
        );
    });

    test('keeps the Draft Dataset when a file is missing from the uploaded manifest', async () => {
        const dataset = { uuid: 'dataset-uuid', status: 'draft' };
        const task = {
            uuid: 'task-uuid',
            project: PROJECT,
            archiveMission: { uuid: 'mission-uuid' },
            dataset,
            sourceType: 'upload',
            config: { origin: 'real' },
            status: 'uploading',
            progress: 0,
            manifest: {
                files: [
                    {
                        relativePath: 'data/episode.mcap',
                        size: 123,
                        objectKey:
                            'collection-tasks/task-uuid/data/episode.mcap',
                    },
                ],
            },
        };
        const dataStorage = { listFiles: jest.fn(async () => []) };
        const { service } = createService({ existingTask: task, dataStorage });

        await expect(
            service.finalizeCollectionTask({
                taskUuid: 'task-uuid',
                uploadedFiles: [],
                dataset: {
                    path: '/artifacts/task-uuid',
                    format: 'mcap',
                    version: '1',
                    totalEpisodes: 1,
                    totalFrames: 10,
                    fps: 10,
                    robotType: 'robot',
                    origin: 'real',
                },
            }),
        ).rejects.toBeInstanceOf(BadRequestException);
        expect(task.status).toBe('failed');
        expect(dataset.status).toBe('draft');
    });

    test('binds a legacy archive Mission or creates an isolated compatibility Mission', async () => {
        const legacyTask = {
            uuid: 'legacy-task-uuid',
            name: 'Legacy dataset',
            sourceType: 'legacy',
            project: PROJECT,
            archiveMission: null,
        };
        const manager = {
            findOne: jest.fn(async (entity: unknown) =>
                entity === CollectionTaskEntity ? legacyTask : null,
            ),
            create: jest.fn(
                (_entity: unknown, value: Record<string, unknown>) => value,
            ),
            save: jest.fn(
                async (_entity: unknown, value: Record<string, unknown>) => ({
                    ...value,
                    uuid: 'compat-mission-uuid',
                }),
            ),
        };
        const dataSource = {
            transaction: jest.fn(
                async (callback: (tx: typeof manager) => Promise<unknown>) =>
                    callback(manager),
            ),
        };
        const service = new RdsService(
            {} as any,
            {} as any,
            {} as any,
            dataSource as any,
            {} as any,
            {} as any,
        );

        await expect(
            service.ensureCollectionArchiveMission(
                legacyTask.uuid,
                USER,
                undefined,
            ),
        ).resolves.toEqual({ missionUuid: 'compat-mission-uuid' });
        expect(legacyTask.archiveMission).toMatchObject({
            uuid: 'compat-mission-uuid',
            project: PROJECT,
        });
        expect(manager.create).toHaveBeenCalledWith(
            MissionEntity,
            expect.objectContaining({
                name: expect.stringContaining('Legacy dataset Archive'),
                project: PROJECT,
                creator: USER,
            }),
        );
    });
});

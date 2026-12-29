import {
    CompleteMultipartUploadCommand,
    CreateMultipartUploadCommand,
    PutObjectCommand,
    S3Client,
    UploadPartCommand,
} from '@aws-sdk/client-s3';
import axios from 'src/api/axios';

export interface CollectionFile {
    relativePath: string;
    size: number;
    file?: File;
}

export interface CollectionTaskInit {
    taskUuid: string;
    projectUuid: string;
    missionUuid: string;
    datasetUuid: string;
    status: string;
    datasetStatus: 'draft' | 'ready';
}

interface UploadPart {
    partNumber: number;
    etag: string;
}

interface UploadFileSession extends CollectionFile {
    objectKey: string;
    uploaded: boolean;
    multipartUploadId?: string;
    completedParts?: UploadPart[];
    accessCredentials: {
        accessKey: string;
        secretKey: string;
        sessionToken: string;
    } | null;
}

interface UploadSession {
    uploadSessionId: string;
    endpoint: string;
    bucket: string;
    region: string;
    files: UploadFileSession[];
}

const rdsApiBase = import.meta.env.DEV ? '/rds-api/api' : '/rds-app/api';

export async function initializeCollectionTask(
    payload: Record<string, unknown>,
    requestKey: string,
): Promise<CollectionTaskInit> {
    const { data } = await axios.post<CollectionTaskInit>(
        '/rds/collection-tasks',
        payload,
        { headers: { 'Idempotency-Key': requestKey } },
    );
    return data;
}

export async function uploadCollectionFolder(
    taskUuid: string,
    files: CollectionFile[],
    onProgress: (uploaded: number, total: number) => void,
    shouldPause: () => boolean,
): Promise<Record<string, unknown>> {
    const { data: session } = await axios.post<UploadSession>(
        `/rds/collection-tasks/${taskUuid}/upload-session`,
        { taskUuid },
    );
    const totalBytes = files.reduce((total, file) => total + file.size, 0);
    let uploadedBytes = 0;
    const uploadedFiles: CollectionFile[] = [];

    for (const sessionFile of session.files) {
        if (shouldPause()) throw new Error('UPLOAD_PAUSED');
        const localFile = files.find(
            (file) => file.relativePath === sessionFile.relativePath,
        )?.file;
        if (!localFile) {
            throw new Error(
                `请重新选择文件夹，缺少文件：${sessionFile.relativePath}`,
            );
        }
        if (sessionFile.uploaded) {
            uploadedFiles.push({
                relativePath: sessionFile.relativePath,
                size: sessionFile.size,
            });
            uploadedBytes += sessionFile.size;
            onProgress(uploadedBytes, totalBytes);
            continue;
        }
        if (!sessionFile.accessCredentials) {
            throw new Error(`无法取得上传凭证：${sessionFile.relativePath}`);
        }

        const client = new S3Client({
            endpoint: session.endpoint,
            region: session.region,
            forcePathStyle: true,
            // Workaround for https://github.com/aws/aws-sdk-js-v3/issues/6834
            requestChecksumCalculation: 'WHEN_REQUIRED',
            credentials: {
                accessKeyId: sessionFile.accessCredentials.accessKey,
                secretAccessKey: sessionFile.accessCredentials.secretKey,
                sessionToken: sessionFile.accessCredentials.sessionToken,
            },
        });
        let uploadId = sessionFile.multipartUploadId;
        let parts = [...(sessionFile.completedParts ?? [])];
        try {
            const chunkSize = 64 * 1024 * 1024;
            const completed = new Set(parts.map((part) => part.partNumber));
            for (const partNumber of completed) {
                const start = (partNumber - 1) * chunkSize;
                uploadedBytes += Math.max(
                    0,
                    Math.min(chunkSize, localFile.size - start),
                );
            }
            onProgress(uploadedBytes, totalBytes);
            if (localFile.size === 0) {
                await client.send(
                    new PutObjectCommand({
                        Bucket: session.bucket,
                        Key: sessionFile.objectKey,
                        Body: new Uint8Array(),
                    }),
                );
                await axios.patch(
                    `/rds/collection-tasks/${taskUuid}/upload-progress`,
                    {
                        uploadSessionId: session.uploadSessionId,
                        relativePath: sessionFile.relativePath,
                        multipartUploadId: uploadId ?? 'empty-file',
                        completedParts: [],
                        uploaded: true,
                    },
                );
                uploadedFiles.push({
                    relativePath: sessionFile.relativePath,
                    size: sessionFile.size,
                });
                continue;
            }
            if (!uploadId) {
                const created = await client.send(
                    new CreateMultipartUploadCommand({
                        Bucket: session.bucket,
                        Key: sessionFile.objectKey,
                    }),
                );
                if (!created.UploadId)
                    throw new Error('对象存储没有返回分块上传 ID');
                uploadId = created.UploadId;
            }
            for (
                let start = 0, partNumber = 1;
                start < localFile.size;
                start += chunkSize, partNumber++
            ) {
                if (shouldPause()) throw new Error('UPLOAD_PAUSED');
                if (completed.has(partNumber)) continue;
                const result = await client.send(
                    new UploadPartCommand({
                        Bucket: session.bucket,
                        Key: sessionFile.objectKey,
                        UploadId: uploadId,
                        PartNumber: partNumber,
                        Body: localFile.slice(
                            start,
                            Math.min(start + chunkSize, localFile.size),
                        ),
                    }),
                );
                if (!result.ETag)
                    throw new Error(`分块 ${partNumber} 缺少 ETag`);
                parts.push({ partNumber, etag: result.ETag });
                await axios.patch(
                    `/rds/collection-tasks/${taskUuid}/upload-progress`,
                    {
                        uploadSessionId: session.uploadSessionId,
                        relativePath: sessionFile.relativePath,
                        multipartUploadId: uploadId,
                        completedParts: parts,
                        uploaded: false,
                    },
                );
                uploadedBytes += Math.min(chunkSize, localFile.size - start);
                onProgress(uploadedBytes, totalBytes);
            }
            if (shouldPause()) throw new Error('UPLOAD_PAUSED');
            await client.send(
                new CompleteMultipartUploadCommand({
                    Bucket: session.bucket,
                    Key: sessionFile.objectKey,
                    UploadId: uploadId,
                    MultipartUpload: {
                        Parts: parts
                            .sort((a, b) => a.partNumber - b.partNumber)
                            .map((part) => ({
                                PartNumber: part.partNumber,
                                ETag: part.etag,
                            })),
                    },
                }),
            );
            await axios.patch(
                `/rds/collection-tasks/${taskUuid}/upload-progress`,
                {
                    uploadSessionId: session.uploadSessionId,
                    relativePath: sessionFile.relativePath,
                    multipartUploadId: uploadId,
                    completedParts: parts,
                    uploaded: true,
                },
            );
            uploadedFiles.push({
                relativePath: sessionFile.relativePath,
                size: sessionFile.size,
            });
        } finally {
            client.destroy();
        }
    }
    if (shouldPause()) throw new Error('UPLOAD_PAUSED');

    const { data: prepared } = await axios.post<Record<string, unknown>>(
        `${rdsApiBase}/collection-tasks/${taskUuid}/prepare-upload`,
        {
            files: session.files,
            manifest: files.map(({ relativePath, size }) => ({
                relativePath,
                size,
            })),
            endpoint: session.endpoint,
            bucket: session.bucket,
            region: session.region,
        },
    );
    return {
        ...prepared,
        uploadSessionId: session.uploadSessionId,
        uploadedFiles,
    };
}

export async function finalizeCollectionTask(
    taskUuid: string,
    prepared: Record<string, unknown>,
    uploadedFiles: CollectionFile[],
    origin: 'real' | 'synthetic' | 'mixed',
): Promise<CollectionTaskInit> {
    const { data } = await axios.post<CollectionTaskInit>(
        `/rds/collection-tasks/${taskUuid}/finalize`,
        {
            taskUuid,
            uploadedFiles: uploadedFiles.map(({ relativePath, size }) => ({
                relativePath,
                size,
            })),
            dataset: {
                path: prepared.path,
                format: prepared.format,
                version: prepared.version || 'unknown',
                totalEpisodes: Number(prepared.total_episodes ?? 0),
                totalFrames: Number(prepared.total_frames ?? 0),
                fps: Number(prepared.fps ?? 0),
                robotType: String(prepared.robot_type ?? ''),
                origin,
            },
        },
    );
    return data;
}

export async function setCollectionTaskUploadAction(
    taskUuid: string,
    action: 'pause-upload' | 'resume-upload' | 'cancel-upload',
): Promise<void> {
    await axios.post(`/rds/collection-tasks/${taskUuid}/${action}`);
}

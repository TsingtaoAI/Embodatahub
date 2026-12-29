<template>
    <div class="q-pa-lg collection-task-wizard">
        <div class="text-h4 q-mb-sm">新建采集任务</div>
        <div class="text-body1 text-grey-7 q-mb-lg">
            先读取数据清单，再创建任务和 Draft
            数据集。核对通过后，数据集才会开放质检。
        </div>

        <q-card flat bordered class="q-pa-lg q-mb-lg">
            <div class="text-h6 q-mb-md">1. 选择项目</div>
            <q-option-group
                v-model="projectMode"
                :options="projectModes"
                inline
            />
            <q-select
                v-if="projectMode === 'existing'"
                v-model="selectedProjectUuid"
                :options="projects"
                option-label="name"
                option-value="uuid"
                emit-value
                map-options
                outlined
                label="已有项目"
                class="q-mt-md"
                :loading="projectsLoading"
            />
            <div v-else class="row q-col-gutter-md q-mt-sm">
                <q-input
                    v-model="newProjectName"
                    outlined
                    label="项目名称"
                    class="col-12 col-md-6"
                />
                <q-input
                    v-model="newProjectDescription"
                    outlined
                    label="项目说明"
                    class="col-12 col-md-6"
                />
            </div>
        </q-card>

        <q-card flat bordered class="q-pa-lg q-mb-lg">
            <div class="text-h6 q-mb-md">2. 核对数据清单</div>
            <q-select
                v-model="sourceType"
                :options="sourceOptions"
                emit-value
                map-options
                outlined
                label="数据来源方式"
                class="q-mb-md"
                :disable="route.query.sourceType === 'open_dataset'"
            />
            <div
                v-if="sourceType === 'server_path'"
                class="row q-gutter-sm q-mb-md"
            >
                <q-input
                    v-model="sourcePath"
                    outlined
                    label="服务器上的数据目录"
                    class="col"
                />
                <q-btn
                    color="primary"
                    label="读取目录清单"
                    :loading="preparingSource"
                    @click="prepareServerPath"
                />
            </div>
            <q-input
                v-model="taskName"
                outlined
                label="任务名称"
                class="q-mb-md"
            />
            <q-select
                v-model="origin"
                :options="originOptions"
                emit-value
                map-options
                outlined
                label="数据来源声明"
                class="q-mb-md"
            />
            <input
                v-if="sourceType === 'upload'"
                ref="folderInput"
                type="file"
                webkitdirectory
                multiple
                class="hidden"
                @change="readFolder"
            />
            <q-btn
                v-if="sourceType === 'upload'"
                color="primary"
                icon="sym_o_folder_open"
                label="选择文件夹"
                :disable="busy"
                @click="folderInput?.click()"
            />
            <div v-if="files.length" class="q-mt-md">
                <div class="text-body2">
                    {{ files.length }} 个文件 · {{ formatBytes(totalBytes) }}
                </div>
                <q-list bordered separator class="q-mt-sm manifest-list">
                    <q-item
                        v-for="file in files.slice(0, 20)"
                        :key="file.relativePath"
                    >
                        <q-item-section>{{ file.relativePath }}</q-item-section>
                        <q-item-section side>{{
                            formatBytes(file.size)
                        }}</q-item-section>
                    </q-item>
                    <q-item v-if="files.length > 20"
                        ><q-item-section class="text-grey-7"
                            >还有 {{ files.length - 20 }} 个文件</q-item-section
                        ></q-item
                    >
                </q-list>
                <div class="text-caption text-grey-7 q-mt-sm">
                    {{
                        sourceType === 'upload'
                            ? '上传结束后会再次核对文件路径、数量和大小。'
                            : '已下载数据集的文件清单已读取，将按原路径接入。'
                    }}
                </div>
            </div>
        </q-card>

        <q-card v-if="task" flat bordered class="q-pa-lg">
            <div class="text-h6 q-mb-sm">3. 任务与上传</div>
            <div class="text-body2 q-mb-md">
                任务 {{ task.taskUuid }} · 数据集 Draft {{ task.datasetUuid }}
            </div>
            <q-linear-progress
                :value="progress / 100"
                color="primary"
                size="12px"
                rounded
            />
            <div class="q-mt-sm">
                {{ Math.round(progress) }}% · {{ statusText }}
            </div>
            <div v-if="error" class="text-negative q-mt-md">{{ error }}</div>
            <div class="row q-gutter-sm q-mt-md">
                <q-btn
                    v-if="
                        !busy &&
                        task.datasetStatus !== 'ready' &&
                        task.status !== 'cancelled'
                    "
                    color="primary"
                    :label="
                        sourceType === 'upload'
                            ? paused
                                ? '继续上传'
                                : '开始上传'
                            : '重新校验'
                    "
                    @click="startUpload"
                />
                <q-btn
                    v-if="busy"
                    outline
                    color="primary"
                    label="暂停"
                    @click="pauseUpload"
                />
                <q-btn
                    v-if="
                        task.datasetStatus !== 'ready' &&
                        task.status !== 'cancelled'
                    "
                    outline
                    color="negative"
                    label="取消任务"
                    :disable="cancelRequested"
                    @click="cancelUpload"
                />
                <q-btn
                    v-if="task.datasetStatus === 'ready'"
                    color="positive"
                    label="打开质检"
                    @click="openQuality"
                />
            </div>
        </q-card>

        <div v-if="!task" class="row justify-end">
            <q-btn
                color="primary"
                :label="
                    sourceType === 'upload'
                        ? '创建任务并上传'
                        : '创建任务并校验'
                "
                :loading="busy"
                :disable="!canInitialize"
                @click="initializeAndUpload"
            />
        </div>
        <q-banner
            v-if="error && !task"
            class="bg-red-1 text-negative q-mt-md"
            rounded
            >{{ error }}</q-banner
        >
    </div>
</template>

<script setup lang="ts">
import type { ProjectDto } from '@rslstudio/api-dto/types/project/base-project.dto';
import axios from 'src/api/axios';
import ROUTES from 'src/router/routes';
import { buildCollectionManifest } from 'src/services/collection-manifest';
import {
    finalizeCollectionTask,
    initializeCollectionTask,
    setCollectionTaskUploadAction,
    uploadCollectionFolder,
    type CollectionFile,
    type CollectionTaskInit,
} from 'src/services/collection-task-service';
import { filteredProjects } from 'src/services/queries/project';
import { computed, onMounted, ref } from 'vue';
import { useRoute, useRouter } from 'vue-router';

const route = useRoute();
const router = useRouter();
const folderInput = ref<HTMLInputElement>();
const files = ref<CollectionFile[]>([]);
const sourceType = ref<'upload' | 'server_path' | 'open_dataset'>('upload');
const sourceJobUuid = ref('');
const sourcePath = ref('');
const sourcePrepared = ref<Record<string, unknown> | null>(null);
const preparingSource = ref(false);
const projects = ref<ProjectDto[]>([]);
const projectsLoading = ref(false);
const projectMode = ref<'existing' | 'new'>('existing');
const selectedProjectUuid = ref(
    typeof route.query.projectUuid === 'string'
        ? route.query.projectUuid
        : undefined,
);
const newProjectName = ref('');
const newProjectDescription = ref('');
const taskName = ref('');
const origin = ref<'real' | 'synthetic' | 'mixed'>();
const task = ref<CollectionTaskInit>();
const requestKey = ref(crypto.randomUUID());
const progress = ref(0);
const busy = ref(false);
const paused = ref(false);
const pauseRequested = ref(false);
const cancelRequested = ref(false);
const error = ref('');
const totalBytes = computed(() =>
    files.value.reduce((total, file) => total + file.size, 0),
);
const canInitialize = computed(
    () =>
        (sourceType.value === 'upload'
            ? files.value.length > 0
            : !!sourcePrepared.value) &&
        !!origin.value &&
        taskName.value.trim() &&
        (projectMode.value === 'new'
            ? newProjectName.value.trim()
            : !!selectedProjectUuid.value) &&
        !busy.value,
);
const statusText = computed(() =>
    task.value?.datasetStatus === 'ready'
        ? '校验通过，数据集已就绪'
        : task.value?.status === 'cancelled'
          ? '任务已取消'
          : paused.value
            ? '已暂停，可重新选择原文件夹后续传'
            : '等待上传',
);
const projectModes = [
    { label: '追加到已有项目', value: 'existing' },
    { label: '新建项目', value: 'new' },
];
const originOptions = [
    { label: '真实采集', value: 'real' },
    { label: '仿真数据', value: 'synthetic' },
    { label: '混合来源', value: 'mixed' },
];
const sourceOptions = [
    { label: '上传本地文件夹', value: 'upload' },
    { label: '复用服务器目录', value: 'server_path' },
    { label: '使用已下载的开源数据集', value: 'open_dataset' },
];

onMounted(async () => {
    if (
        route.query.sourceType === 'open_dataset' &&
        typeof route.query.jobUuid === 'string'
    ) {
        sourceType.value = 'open_dataset';
        sourceJobUuid.value = route.query.jobUuid;
        taskName.value = '开源数据集';
        try {
            const base = import.meta.env.DEV ? '/rds-api/api' : '/rds-app/api';
            const { data } = await axios.post(`${base}/collection/prepare`, {
                source_type: 'open_dataset',
                source_ref: { job_id: sourceJobUuid.value },
            });
            sourcePrepared.value = data;
            const manifest = Array.isArray(data.manifest) ? data.manifest : [];
            files.value = manifest.map(
                (entry: { path: string; size: number }) => ({
                    relativePath: entry.path,
                    size: entry.size,
                }),
            );
        } catch (cause) {
            error.value =
                cause instanceof Error
                    ? cause.message
                    : '读取已下载数据集清单失败';
        }
    }
    projectsLoading.value = true;
    try {
        const result = await filteredProjects(100, 0, 'name');
        projects.value = result.data;
    } catch (cause) {
        error.value =
            cause instanceof Error ? cause.message : '项目列表加载失败';
    } finally {
        projectsLoading.value = false;
    }
});

function readFolder(event: Event) {
    const input = event.target as HTMLInputElement;
    const selected = Array.from(input.files ?? []);
    if (!selected.length) return;
    try {
        files.value = buildCollectionManifest(selected);
    } catch (cause) {
        files.value = [];
        error.value =
            cause instanceof Error ? cause.message : '文件清单读取失败';
        return;
    }
    requestKey.value = crypto.randomUUID();
    if (!taskName.value)
        taskName.value = selected[0]?.name.split('.')[0] || '数据采集';
    error.value = '';
}

async function prepareServerPath() {
    const path = sourcePath.value.trim();
    if (!path) {
        error.value = '请输入服务器上的数据目录';
        return;
    }
    preparingSource.value = true;
    error.value = '';
    sourcePrepared.value = null;
    try {
        const base = import.meta.env.DEV ? '/rds-api/api' : '/rds-app/api';
        const { data } = await axios.post(`${base}/collection/prepare`, {
            source_type: 'server_path',
            source_ref: { path },
        });
        sourcePrepared.value = data;
        const manifest = Array.isArray(data.manifest) ? data.manifest : [];
        files.value = manifest.map((entry: { path: string; size: number }) => ({
            relativePath: entry.path,
            size: entry.size,
        }));
        requestKey.value = crypto.randomUUID();
        if (!taskName.value)
            taskName.value =
                path.split(/[\\/]/).filter(Boolean).pop() || '数据采集';
    } catch (cause) {
        error.value =
            cause instanceof Error ? cause.message : '读取服务器目录清单失败';
    } finally {
        preparingSource.value = false;
    }
}

async function initializeAndUpload() {
    if (!canInitialize.value) return;
    busy.value = true;
    error.value = '';
    try {
        task.value = await initializeCollectionTask(
            {
                name: taskName.value.trim(),
                ...(projectMode.value === 'existing'
                    ? { projectUuid: selectedProjectUuid.value }
                    : {
                          newProject: {
                              name: newProjectName.value.trim(),
                              description:
                                  newProjectDescription.value.trim() ||
                                  '通过采集向导创建',
                          },
                      }),
                sourceType: sourceType.value,
                sourceRef: {
                    ...(sourceType.value === 'open_dataset'
                        ? { jobUuid: sourceJobUuid.value }
                        : sourceType.value === 'server_path'
                          ? { path: sourcePath.value.trim() }
                          : {}),
                    fileCount: files.value.length,
                    totalBytes: totalBytes.value,
                },
                config: { origin: origin.value },
                manifest: files.value.map(({ relativePath, size }) => ({
                    relativePath,
                    size,
                })),
            },
            requestKey.value,
        );
        busy.value = false;
        if (sourceType.value === 'upload') {
            await startUpload();
        } else {
            if (!task.value || !sourcePrepared.value) return;
            task.value = await finalizeCollectionTask(
                task.value.taskUuid,
                sourcePrepared.value,
                files.value,
                origin.value!,
            );
            progress.value = 100;
        }
    } catch (cause) {
        error.value =
            cause instanceof Error ? cause.message : '创建采集任务失败';
    } finally {
        busy.value = false;
    }
}

async function startUpload() {
    if (!task.value) return;
    busy.value = true;
    pauseRequested.value = false;
    error.value = '';
    try {
        if (sourceType.value !== 'upload') {
            if (!sourcePrepared.value) throw new Error('数据集清单尚未读取');
            task.value = await finalizeCollectionTask(
                task.value.taskUuid,
                sourcePrepared.value,
                files.value,
                origin.value!,
            );
            progress.value = 100;
            return;
        }
        if (paused.value)
            await setCollectionTaskUploadAction(
                task.value.taskUuid,
                'resume-upload',
            );
        const prepared = await uploadCollectionFolder(
            task.value.taskUuid,
            files.value,
            (uploaded, total) => {
                progress.value = total ? (uploaded / total) * 100 : 100;
            },
            () => pauseRequested.value,
        );
        if (pauseRequested.value) return;
        const uploadedFiles = prepared.uploadedFiles as CollectionFile[];
        task.value = await finalizeCollectionTask(
            task.value.taskUuid,
            prepared,
            uploadedFiles,
            origin.value!,
        );
        progress.value = 100;
        paused.value = false;
    } catch (cause) {
        if (cause instanceof Error && cause.message === 'UPLOAD_PAUSED') {
            if (cancelRequested.value) {
                await setCollectionTaskUploadAction(
                    task.value.taskUuid,
                    'cancel-upload',
                );
                error.value = '任务已取消';
            } else {
                await setCollectionTaskUploadAction(
                    task.value.taskUuid,
                    'pause-upload',
                );
                paused.value = true;
            }
        } else {
            error.value =
                cause instanceof Error ? cause.message : '上传或校验失败';
        }
    } finally {
        busy.value = false;
    }
}

async function pauseUpload() {
    if (!task.value) return;
    pauseRequested.value = true;
}

async function cancelUpload() {
    if (!task.value) return;
    if (busy.value) {
        cancelRequested.value = true;
        pauseRequested.value = true;
        return;
    }
    await setCollectionTaskUploadAction(task.value.taskUuid, 'cancel-upload');
    paused.value = false;
    error.value = '任务已取消';
}

function openQuality() {
    if (!task.value) return;
    void router.push({
        path: ROUTES.ROBOT_DATA_STUDIO_VUE.path,
        query: { taskId: task.value.taskUuid },
    });
}

function formatBytes(value: number): string {
    if (value < 1024) return `${value} B`;
    const units = ['KB', 'MB', 'GB', 'TB'];
    let size = value / 1024;
    let unit = units[0];
    for (let index = 1; size >= 1024 && index < units.length; index++) {
        size /= 1024;
        unit = units[index];
    }
    return `${size.toFixed(2)} ${unit}`;
}
</script>

<style scoped>
.collection-task-wizard {
    max-width: 1100px;
    margin: 0 auto;
}
.manifest-list {
    max-height: 380px;
    overflow: auto;
}
</style>

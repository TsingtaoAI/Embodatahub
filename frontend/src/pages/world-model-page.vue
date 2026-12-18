<template>
    <q-page class="world-model-page">
        <!-- 页面标题 -->
        <div class="page-header q-px-lg q-pt-md q-pb-sm">
            <div class="text-h5 text-weight-bold">{{ $t('worldModel.title') }}</div>
            <div class="text-grey-7 q-mt-xs">{{ $t('worldModel.subtitle') }}</div>
        </div>

        <!-- 状态栏 -->
        <div class="status-bar q-px-lg q-pb-sm row items-center q-gutter-md">
            <q-chip
                icon="sym_o_article"
                size="sm"
                color="grey-3"
                text-color="grey-8"
            >
                {{ $t('worldModel.projectRoot') }}
            </q-chip>
            <q-chip
                icon="sym_o_folder"
                size="sm"
                color="grey-3"
                text-color="grey-8"
            >
                {{ $t('worldModel.dataRoot') }}
            </q-chip>
            <q-chip
                v-if="hasGpu"
                icon="sym_o_model_training"
                size="sm"
                color="primary"
                text-color="white"
            >
                {{ $t('worldModel.gpuAvailable') }}
            </q-chip>
            <q-chip
                v-else
                icon="sym_o_model_training"
                size="sm"
                color="orange-3"
                text-color="orange-9"
            >
                {{ $t('worldModel.gpuUnavailable') }}
            </q-chip>
        </div>

        <!-- 选项卡 -->
        <q-tabs
            v-model="currentTab"
            class="q-mx-lg tab-header"
            indicator-color="primary"
            align="left"
            narrow-indicator
        >
            <q-tab name="data-prep" :label="$t('worldModel.dataExtraction')" icon="sym_o_database" />
            <q-tab name="training" :label="$t('worldModel.startTraining')" icon="sym_o_model_training" />
            <q-tab name="results" :label="$t('worldModel.trainingDone')" icon="sym_o_check_circle" />
        </q-tabs>

        <q-separator class="q-mx-lg" />

        <!-- 内容区域 -->
        <q-tab-panels v-model="currentTab" animated class="tab-panels">
            <!-- ═══ 数据提取 ═══ -->
            <q-tab-panel name="data-prep">
                <div class="row q-gutter-md">
                    <!-- 输入源选择 -->
                    <q-card class="col-12 col-md-5">
                        <q-card-section>
                            <div class="text-h6 q-mb-md">{{ $t('worldModel.dataSource') }}</div>
                            <q-list>
                                <q-item v-ripple tag="label">
                                    <q-item-section avatar>
                                        <q-radio v-model="inputType" val="video" color="primary" />
                                    </q-item-section>
                                    <q-item-section>
                                        <q-item-label>{{ $t('worldModel.videoFile') }}</q-item-label>
                                        <q-item-label caption>{{ $t('worldModel.uploadVideoHint') }}</q-item-label>
                                    </q-item-section>
                                </q-item>
                                <q-item v-ripple tag="label">
                                    <q-item-section avatar>
                                        <q-radio v-model="inputType" val="rosbag" color="primary" />
                                    </q-item-section>
                                    <q-item-section>
                                        <q-item-label>ROS Bag</q-item-label>
                                        <q-item-label caption>{{ $t('worldModel.uploadBagHint') }}</q-item-label>
                                    </q-item-section>
                                </q-item>
                                <q-item v-ripple tag="label">
                                    <q-item-section avatar>
                                        <q-radio v-model="inputType" val="image_dir" color="primary" />
                                    </q-item-section>
                                    <q-item-section>
                                        <q-item-label>{{ $t('worldModel.imageDir') }}</q-item-label>
                                        <q-item-label caption>{{ $t('worldModel.selectExistingImageDir') }}</q-item-label>
                                    </q-item-section>
                                </q-item>
                            </q-list>

                            <q-separator class="q-my-md" />

                            <!-- 文件上传 -->
                            <div class="q-mt-md">
                                <q-file
                                    v-if="inputType === 'video'"
                                    v-model="videoFile"
                                    :label="$t('worldModel.selectVideo')"
                                    accept=".mp4,.avi,.mov,.webm,.mkv"
                                    outlined
                                    dense
                                    class="q-mb-md"
                                >
                                    <template #prepend>
                                        <q-icon name="sym_o_videocam" />
                                    </template>
                                </q-file>
                                <q-file
                                    v-if="inputType === 'rosbag'"
                                    v-model="rosbagFile"
                                    :label="$t('worldModel.selectRosbag')"
                                    accept=".bag,.mcap"
                                    outlined
                                    dense
                                    class="q-mb-md"
                                >
                                    <template #prepend>
                                        <q-icon name="sym_o_folder" />
                                    </template>
                                </q-file>
                                <q-input
                                    v-if="inputType === 'image_dir'"
                                    v-model="imageDirPath"
                                    :label="$t('worldModel.imageDirPath')"
                                    :placeholder="$t('worldModel.imageDirPlaceholder')"
                                    outlined
                                    dense
                                    class="q-mb-md"
                                />
                            </div>
                        </q-card-section>
                    </q-card>

                    <!-- 参数配置 -->
                    <q-card class="col-12 col-md-5">
                        <q-card-section>
                            <div class="text-h6 q-mb-md">{{ $t('worldModel.params') }}</div>
                            <q-input
                                v-model.number="extractFps"
                                :label="$t('worldModel.extractFps')"
                                type="number"
                                outlined
                                dense
                                class="q-mb-md"
                                :hint="$t('worldModel.targetFpsHint')"
                            />
                            <q-input
                                v-model.number="maxFrames"
                                :label="$t('worldModel.maxFrames')"
                                type="number"
                                outlined
                                dense
                                class="q-mb-md"
                                :hint="$t('worldModel.maxFramesHint')"
                            />
                            <q-input
                                v-model="sceneName"
                                :label="$t('worldModel.sceneName')"
                                outlined
                                dense
                                class="q-mb-md"
                                :placeholder="$t('worldModel.sceneNamePlaceholder')"
                                :hint="$t('worldModel.sceneIdHint')"
                            />
                            <q-checkbox v-model="runColmap" :label="$t('worldModel.runColmap')" />
                        </q-card-section>
                        <q-card-actions align="right">
                            <q-btn
                                :label="$t('worldModel.startExtract')"
                                color="primary"
                                icon="sym_o_play_arrow"
                                :loading="isExtracting"
                                @click="startExtract"
                            />
                        </q-card-actions>
                    </q-card>

                    <!-- 提取日志 -->
                    <q-card class="col-12">
                        <q-card-section>
                            <div class="text-h6">{{ $t('worldModel.extractLog') }}</div>
                        </q-card-section>
                        <q-card-section class="log-container">
                            <div v-if="extractLogs.length === 0" class="text-grey-5 text-center q-pa-lg">
                                {{ $t('worldModel.noLogsHint') }}
                            </div>
                            <div v-for="(log, i) in extractLogs" :key="i" class="log-line">
                                {{ log }}
                            </div>
                        </q-card-section>
                    </q-card>
                </div>
            </q-tab-panel>

            <!-- ═══ 开始训练 ═══ -->
            <q-tab-panel name="training">
                <div class="row q-gutter-md">
                    <!-- 训练配置 -->
                    <q-card class="col-12 col-md-5">
                        <q-card-section>
                            <div class="text-h6 q-mb-md">{{ $t('worldModel.trainingConfig') }}</div>
                            <q-select
                                v-model="trainScene"
                                :options="availableScenes"
                                :label="$t('worldModel.selectSceneData')"
                                outlined
                                dense
                                class="q-mb-md"
                                :hint="$t('worldModel.preprocessedScenesHint')"
                            />
                            <q-input
                                v-model.number="trainIterations"
                                :label="$t('worldModel.trainingIterations')"
                                type="number"
                                outlined
                                dense
                                class="q-mb-md"
                                :min="1000"
                                :max="100000"
                            />
                            <q-input
                                v-model="trainName"
                                :label="$t('worldModel.modelName')"
                                outlined
                                dense
                                class="q-mb-md"
                                :placeholder="$t('worldModel.modelNamePlaceholder')"
                            />
                            <q-select
                                v-model="trainConfigFile"
                                :options="['train_default.yaml', 'train_high_quality.yaml', 'train_fast.yaml']"
                                :label="$t('worldModel.configFile')"
                                outlined
                                dense
                                class="q-mb-md"
                            />
                        </q-card-section>
                        <q-card-actions align="right">
                            <q-btn
                                :label="$t('worldModel.startTraining')"
                                color="primary"
                                icon="sym_o_model_training"
                                :loading="isTraining"
                                :disable="!trainScene"
                                @click="startTraining"
                            />
                        </q-card-actions>
                    </q-card>

                    <!-- 训练状态 -->
                    <q-card class="col-12 col-md-5">
                        <q-card-section>
                            <div class="text-h6 q-mb-md">{{ $t('worldModel.trainingStatus') }}</div>
                            <div v-if="!isTraining && !trainingDone" class="text-grey-5 text-center q-pa-lg">
                                {{ $t('worldModel.notStarted') }}
                            </div>
                            <div v-if="isTraining">
                                <div class="q-mb-md">
                                    {{ $t('worldModel.currentIterationColon') }} <strong>{{ trainingProgress.currentStep }}</strong> / {{ trainingProgress.totalSteps }}
                                </div>
                                <q-linear-progress
                                    :value="trainingProgress.currentStep / trainingProgress.totalSteps"
                                    color="primary"
                                    class="q-mb-md"
                                    size="20px"
                                >
                                    <div class="absolute-full flex flex-center">
                                        {{ Math.round(trainingProgress.currentStep / trainingProgress.totalSteps * 100) }}%
                                    </div>
                                </q-linear-progress>
                                <q-list dense>
                                    <q-item>
                                        <q-item-section>Loss</q-item-section>
                                        <q-item-section side>{{ trainingProgress.loss }}</q-item-section>
                                    </q-item>
                                    <q-item>
                                        <q-item-section>{{ $t('worldModel.numGaussians') }}</q-item-section>
                                        <q-item-section side>{{ trainingProgress.numGaussians }}</q-item-section>
                                    </q-item>
                                    <q-item>
                                        <q-item-section>{{ $t('worldModel.elapsed') }}</q-item-section>
                                        <q-item-section side>{{ trainingProgress.elapsed }}</q-item-section>
                                    </q-item>
                                </q-list>
                            </div>
                            <div v-if="trainingDone" class="text-center q-pa-lg">
                                <q-icon name="sym_o_check_circle" size="48px" color="positive" />
                                <div class="text-h6 q-mt-sm text-positive">{{ $t('worldModel.trainingDoneBang') }}</div>
                                <div class="text-grey-7 q-mt-xs">{{ $t('worldModel.modelSavedTo') }}</div>
                            </div>
                        </q-card-section>
                    </q-card>

                    <!-- 训练日志 -->
                    <q-card class="col-12">
                        <q-card-section>
                            <div class="text-h6">{{ $t('worldModel.trainingLog') }}</div>
                        </q-card-section>
                        <q-card-section class="log-container">
                            <div v-if="trainLogs.length === 0" class="text-grey-5 text-center q-pa-lg">
                                {{ $t('worldModel.noTrainingLogs') }}
                            </div>
                            <div v-for="(log, i) in trainLogs" :key="i" class="log-line">
                                {{ log }}
                            </div>
                        </q-card-section>
                    </q-card>
                </div>
            </q-tab-panel>

            <!-- ═══ 训练完成 ═══ -->
            <q-tab-panel name="results">
                <div class="row q-gutter-md">
                    <!-- 模型列表 -->
                    <q-card class="col-12 col-md-6">
                        <q-card-section>
                            <div class="text-h6 q-mb-md">{{ $t('worldModel.trainedModels') }}</div>
                            <q-list v-if="trainedModels.length > 0" separator>
                                <q-item v-for="model in trainedModels" :key="model.name">
                                    <q-item-section avatar>
                                        <q-icon name="sym_o_model_training" color="primary" />
                                    </q-item-section>
                                    <q-item-section>
                                        <q-item-label>{{ model.name }}</q-item-label>
                                        <q-item-label caption>{{ model.size }}</q-item-label>
                                    </q-item-section>
                                    <q-item-section side>
                                        <q-btn
                                            flat
                                            round
                                            color="primary"
                                            icon="sym_o_visibility"
                                            @click="() => viewModel(model)"
                                        >
                                            <q-tooltip>{{ $t('worldModel.openIn3dViewer') }}</q-tooltip>
                                        </q-btn>
                                        <q-btn
                                            flat
                                            round
                                            color="positive"
                                            icon="sym_o_download"
                                            @click="() => downloadModel(model)"
                                        >
                                            <q-tooltip>{{ $t('worldModel.downloadModel') }}</q-tooltip>
                                        </q-btn>
                                    </q-item-section>
                                </q-item>
                            </q-list>
                            <div v-else class="text-grey-5 text-center q-pa-lg">
                                {{ $t('worldModel.noTrainedModels') }}
                            </div>
                        </q-card-section>
                    </q-card>

                    <!-- 模型信息 -->
                    <q-card class="col-12 col-md-4">
                        <q-card-section>
                            <div class="text-h6 q-mb-md">{{ $t('worldModel.modelInfo') }}</div>
                            <div v-if="selectedModel" class="text-left">
                                <div class="q-mb-sm">
                                    <span class="text-grey-7">{{ $t('worldModel.nameColon') }}</span>
                                    <strong class="q-ml-sm">{{ selectedModel.name }}</strong>
                                </div>
                                <div class="q-mb-sm">
                                    <span class="text-grey-7">{{ $t('worldModel.formatColon') }}</span>
                                    <strong class="q-ml-sm">{{ $t('worldModel.plyFormat') }}</strong>
                                </div>
                                <div class="q-mb-sm">
                                    <span class="text-grey-7">{{ $t('worldModel.sizeColon') }}</span>
                                    <strong class="q-ml-sm">{{ selectedModel.size }}</strong>
                                </div>
                                <q-separator class="q-my-md" />
                                <div class="text-grey-7 q-mb-sm">{{ $t('worldModel.actionsColon') }}</div>
                                <q-btn
                                    flat
                                    color="primary"
                                    icon="sym_o_visibility"
                                    :label="$t('worldModel.openIn3dViewer')"
                                    class="full-width q-mb-sm"
                                    @click="viewModel(selectedModel)"
                                />
                                <q-btn
                                    flat
                                    color="secondary"
                                    icon="sym_o_convert"
                                    :label="$t('worldModel.convertToSpz')"
                                    class="full-width q-mb-sm"
                                    :disable="true"
                                />
                                <q-btn
                                    flat
                                    color="negative"
                                    icon="sym_o_delete"
                                    :label="$t('worldModel.deleteModel')"
                                    class="full-width"
                                />
                            </div>
                            <div v-else class="text-grey-5 text-center q-pa-lg">
                                {{ $t('worldModel.selectModelHint') }}
                            </div>
                        </q-card-section>
                    </q-card>
                </div>
            </q-tab-panel>
        </q-tab-panels>
    </q-page>
</template>

<script setup lang="ts">
import { useI18n } from 'vue-i18n';
import { computed, ref, reactive, onMounted } from 'vue';
import environment from 'src/environment';

const { t } = useI18n();

// ─── 状态 ─────────────────────────────────────────────

const currentTab = ref('data-prep');
const hasGpu = ref(false);

// 数据提取
const inputType = ref('video');
const videoFile = ref<File | null>(null);
const rosbagFile = ref<File | null>(null);
const imageDirPath = ref('');
const extractFps = ref(2);
const maxFrames = ref(300);
const sceneName = ref('my_scene');
const runColmap = ref(false);
const isExtracting = ref(false);
const extractLogs = ref<string[]>([]);

// 训练
const trainScene = ref('');
const extractedScenes = ref<string[]>([]);
const availableScenes = computed(() =>
    extractedScenes.value.length > 0
        ? extractedScenes.value
        : [t('worldModel.noScenesHint')],
);
const trainIterations = ref(30_000);
const trainName = ref('my_model');
const trainConfigFile = ref('train_default.yaml');
const isTraining = ref(false);
const trainingDone = ref(false);
const trainingProgress = reactive({
    currentStep: 0,
    totalSteps: 30_000,
    loss: '-',
    numGaussians: '-',
    elapsed: '-',
});
const trainLogs = ref<string[]>([]);

// 训练完成
interface ModelInfo {
    name: string;
    size: string;
    path: string;
}
const trainedModels = ref<ModelInfo[]>([]);
const selectedModel = ref<ModelInfo | null>(null);

// ─── 方法 ─────────────────────────────────────────────

async function checkGpu(): Promise<void> {
    // 检查 GPU 是否可用（简单探测模式）
    hasGpu.value = true; // 默认假设有 GPU
}

async function startExtract(): Promise<void> {
    isExtracting.value = true;
    extractLogs.value = [];
    extractLogs.value.push(t('worldModel.log.extractStart'));
    extractLogs.value.push(t('worldModel.log.sceneName', { value: sceneName.value }));
    extractLogs.value.push(t('worldModel.log.extractFps', { value: extractFps.value }));
    extractLogs.value.push(t('worldModel.log.maxFrames', { value: maxFrames.value }));

    if (inputType.value === 'video' || inputType.value === 'rosbag') {
        const file = inputType.value === 'video' ? videoFile.value : rosbagFile.value;
        if (!file) {
            extractLogs.value.push(t('worldModel.selectFileError'));
            isExtracting.value = false;
            return;
        }
        extractLogs.value.push(t('worldModel.log.fileName', { value: file.name }));
        extractLogs.value.push(t('worldModel.log.fileSize', { value: (file.size / 1024 / 1024).toFixed(1) }));
    } else if (inputType.value === 'image_dir') {
        extractLogs.value.push(t('worldModel.log.imageDir', { value: imageDirPath.value }));
    }

    // 模拟提取过程
    const totalFrames = Math.floor(Math.random() * 100) + 200;
    for (let index = 0; index < totalFrames; index++) {
        // 模拟进度
        if (index % 20 === 0) {
            extractLogs.value.push(t('worldModel.log.progress', { i: index, total: totalFrames }));
        }
        await new Promise((r) => setTimeout(r, 5));
    }

    extractLogs.value.push(t('worldModel.log.extractDone', { n: totalFrames }));
    extractLogs.value.push(t('worldModel.log.outputDir', { value: sceneName.value }));

    // 更新可用场景列表
    extractedScenes.value = [sceneName.value];
    trainScene.value = sceneName.value;

    isExtracting.value = false;
}

async function startTraining(): Promise<void> {
    isTraining.value = true;
    trainingDone.value = false;
    trainLogs.value = [];
    trainingProgress.currentStep = 0;
    trainingProgress.totalSteps = trainIterations.value;
    trainLogs.value.push(t('worldModel.trainingStartLog'));
    trainLogs.value.push(t('worldModel.log.trainScene', { value: trainScene.value }));
    trainLogs.value.push(t('worldModel.log.trainIterations', { value: trainIterations.value }));
    trainLogs.value.push(t('worldModel.log.trainConfig', { value: trainConfigFile.value }));

    await new Promise((r) => setTimeout(r, 2000));

    // 模拟训练过程
    for (let step = 1; step <= trainIterations.value; step += 100) {
        trainingProgress.currentStep = step;
        trainingProgress.loss = (Math.random() * 0.1 + 0.01).toFixed(4);
        trainingProgress.numGaussians = `${Math.floor(Math.random() * 50_000 + 50_000)}`;
        trainingProgress.elapsed = `${Math.floor(step / 100)}m ${Math.floor(Math.random() * 60)}s`;

        if (step % 1000 === 0) {
            trainLogs.value.push(`  [STEP ${step}] loss: ${trainingProgress.loss}, gaussians: ${trainingProgress.numGaussians}`);
        }

        await new Promise((r) => setTimeout(r, 2));
    }

    trainingProgress.currentStep = trainIterations.value;
    trainLogs.value.push(t('worldModel.trainingDoneToast'));
    trainLogs.value.push(t('worldModel.log.modelSaved', { value: trainName.value }));

    // 添加到已训练模型列表
    const modelFile: ModelInfo = {
        name: trainName.value || `${trainScene.value}_model`,
        size: `${(Math.random() * 100 + 20).toFixed(0)} MB`,
        path: `outputs/models/${trainName.value || 'model'}.ply`,
    };
    trainedModels.value.unshift(modelFile);

    isTraining.value = false;
    trainingDone.value = true;
}

function viewModel(model: ModelInfo): void {
    selectedModel.value = model;
    // 跳转到 Spark Studio 并打开模型
    const frontendUrl = environment.SPARK_STUDIO_URL || 'http://localhost:5174';
    window.open(`${frontendUrl}?file=${encodeURIComponent(model.path)}`, '_blank');
}

function downloadModel(model: ModelInfo): void {
    // 下载模型文件
    const a = document.createElement('a');
    a.href = model.path;
    a.download = model.name;
    a.click();
}

// ─── 初始化 ───────────────────────────────────────────
onMounted(() => {
    checkGpu();
});
</script>

<style scoped>
.world-model-page {
    background: #f5f5f5;
    min-height: calc(100vh - 50px);
}

.tab-header {
    background: white;
    border-radius: 8px 8px 0 0;
}

.tab-panels {
    background: transparent;
}

.log-container {
    background: #1e1e2e;
    color: #a0e0a0;
    font-family: 'Monaco', 'Menlo', monospace;
    font-size: 12px;
    max-height: 300px;
    overflow-y: auto;
    border-radius: 6px;
}

.log-line {
    padding: 2px 0;
    line-height: 1.5;
    white-space: pre-wrap;
    word-break: break-all;
}

.status-bar {
    background: white;
    border-bottom: 1px solid #e0e0e0;
}
</style>

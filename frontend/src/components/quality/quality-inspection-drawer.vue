<template>
    <Drawer
        :open="open"
        :size="'min(1760px, calc(100vw - 96px))'"
        :resizable="true"
        :z-index="3000"
        :destroy-on-hidden="true"
        root-class="quality-inspection-drawer"
        :title="`质检工作台 · ${taskName}`"
        @update:open="emit('update:open', $event)"
    >
        <Suspense v-if="open && taskUuid">
            <TaskQualityPanel
                :task-id="taskUuid"
                :language="rdsLanguage"
                api-base="/rds-api"
            />
            <template #fallback>
                <Spin class="quality-inspection-drawer__loading" />
            </template>
        </Suspense>

        <template #footer>
            <div class="quality-inspection-drawer__footer">
                <span
                    v-if="contextError"
                    class="quality-inspection-drawer__footer-error"
                >
                    {{ contextError }}
                </span>
                <span v-else class="quality-inspection-drawer__footer-status">
                    {{ archiveStatusText }}
                </span>
                <Button size="small" @click="exportModalOpen = true">
                    {{ exportButtonLabel }}
                </Button>
                <Button size="small" @click="archiveModalOpen = true">
                    {{ copy.archive.archiveEpisode }}
                </Button>
            </div>
        </template>
    </Drawer>

    <Modal
        v-model:open="exportModalOpen"
        :title="copy.exportPanel.title"
        :width="760"
        :footer="null"
        :destroy-on-hidden="true"
        :z-index="3010"
        root-class="quality-inspection-drawer__modal"
    >
        <div class="quality-inspection-drawer__episode-checks">
            <Checkbox
                :checked="
                    checkedIndexes.length === episodes.length &&
                    episodes.length > 0
                "
                :indeterminate="
                    checkedIndexes.length > 0 &&
                    checkedIndexes.length < episodes.length
                "
                @update:checked="toggleAllEpisodes"
            >
                {{ copy.exportPanel.allEpisodes }}
            </Checkbox>
            <CheckboxGroup
                v-model:value="checkedIndexes"
                :options="episodeCheckOptions"
            />
        </div>
        <ExportPanel
            :copy="copy"
            :formats="availableFormats"
            :format="exportFormat"
            :output-dir="exportOutputDir"
            :scope="exportScope"
            :count="exportIndexes.length"
            :checked-count="checkedIndexes.length"
            :cleaning-ready="false"
            :pending="exportPending"
            :montage-pending="montagePending"
            :montage-disabled="checkedIndexes.length === 0"
            :montage-url="montageUrl"
            @update:format="exportFormat = $event"
            @update:output-dir="exportOutputDir = $event"
            @update:scope="exportScope = $event"
            @export="handleExport"
            @montage="handleMontage"
        />
        <Alert v-if="exportError" type="error" :title="exportError" />
        <p v-if="exportResult" class="quality-inspection-drawer__export-result">
            {{ copy.viewer.exportedPrefix }}
            {{ exportResult.episode_count }}
            {{ copy.viewer.episodeCountSuffix }}
            {{ exportResult.output_path }} · {{ copy.viewer.report }}:
            {{ exportResult.report_path }}
        </p>
    </Modal>

    <Modal
        v-model:open="archiveModalOpen"
        :title="copy.archive.title"
        :width="760"
        :footer="null"
        :destroy-on-hidden="true"
        :z-index="3010"
        root-class="quality-inspection-drawer__modal"
    >
        <div class="quality-inspection-drawer__mission">
            <span class="quality-inspection-drawer__mission-label">
                {{ copy.archive.mission }}
            </span>
            <Select
                :value="missionUuid"
                :options="missionOptions"
                :placeholder="copy.archive.chooseMission"
                :loading="missionsLoading"
                @update:value="
                    missionUuid = $event == null ? null : String($event)
                "
            />
            <Button
                size="small"
                :disabled="!missionUuid"
                :loading="missionSaving"
                @click="saveMission"
            >
                {{ saveConfigLabel }}
            </Button>
        </div>
        <ArchivePanel
            :copy="copy"
            :mission-uuid="missionUuid"
            :pending="archivePending"
            :checked-count="checkedIndexes.length"
            :state="archiveState"
            :results="lastArchiveRun"
            :error="archiveError"
            @archive="handleArchive"
        />
    </Modal>
</template>

<script setup lang="ts">
import {
    Alert,
    Button,
    Checkbox,
    CheckboxGroup,
    Drawer,
    Modal,
    Select,
    Spin,
} from 'antdv-next';
import { computed, defineAsyncComponent, ref, watch } from 'vue';
import { useI18n } from 'vue-i18n';
import {
    apiUrl,
    archiveEpisodes,
    configureApiBase,
    createMontage,
    exportDataset,
    getArchiveState,
    listEpisodes,
    listFormats,
    listProjectMissions,
    loadCollectionTaskContext,
    setArchiveMission,
    type ArchiveItem,
    type ArchiveState,
    type Episode,
    type ExportResult,
    type FormatInfo,
    type MissionOption,
    type Project,
} from './workbench/api';
import ArchivePanel from './workbench/components/quality/ArchivePanel.vue';
import ExportPanel from './workbench/components/quality/ExportPanel.vue';
import { translations } from './workbench/i18n';

type ExportScope =
    | 'selected'
    | 'all'
    | 'filtered'
    | 'checked'
    | 'status_passed'
    | 'status_review'
    | 'status_excluded';

const TaskQualityPanel = defineAsyncComponent(
    () => import('./task-quality-panel.vue'),
);

const props = defineProps<{
    open: boolean;
    taskUuid: string;
    taskName?: string;
}>();

const emit = defineEmits<{
    'update:open': [value: boolean];
}>();

configureApiBase('/rds-api');

const { locale } = useI18n();
const rdsLanguage = computed(() => (locale.value === 'zh-CN' ? 'zh' : 'en'));
const copy = computed(() => translations[rdsLanguage.value]);
const saveConfigLabel = computed(() =>
    rdsLanguage.value === 'zh' ? '保存配置' : 'Save',
);
const exportButtonLabel = computed(() =>
    rdsLanguage.value === 'zh' ? '导出' : 'Export',
);

const exportModalOpen = ref(false);
const archiveModalOpen = ref(false);
const project = ref<Project | null>(null);
const episodes = ref<Episode[]>([]);
const checkedIndexes = ref<number[]>([]);
const availableFormats = ref<FormatInfo[]>([]);
const exportFormat = ref('act_hdf5');
const exportOutputDir = ref('');
const exportScope = ref<ExportScope>('all');
const exportPending = ref(false);
const exportError = ref<string | null>(null);
const exportResult = ref<ExportResult | null>(null);
const montagePending = ref(false);
const montageUrl = ref<string | null>(null);
const archiveState = ref<ArchiveState | null>(null);
const missions = ref<MissionOption[]>([]);
const missionsLoading = ref(false);
const missionSaving = ref(false);
const missionUuid = ref<string | null>(null);
const archivePending = ref(false);
const archiveError = ref<string | null>(null);
const lastArchiveRun = ref<ArchiveItem[] | null>(null);
const contextError = ref<string | null>(null);

const episodeCheckOptions = computed(() =>
    episodes.value.map((episode) => ({
        label: `Episode ${String(episode.episode_index).padStart(6, '0')}`,
        value: episode.episode_index,
    })),
);
const missionOptions = computed(() =>
    missions.value.map((mission) => ({
        label: mission.name,
        value: mission.uuid,
    })),
);
const exportIndexes = computed(() => {
    if (exportScope.value === 'checked') return checkedIndexes.value;
    if (exportScope.value === 'selected') {
        return checkedIndexes.value.slice(0, 1);
    }
    return episodes.value.map((episode) => episode.episode_index);
});
const archiveStatusText = computed(() => {
    if (!missionUuid.value) return copy.value.archive.missionUnbound;
    const summary = archiveState.value?.summary;
    return summary
        ? copy.value.archive.summary(
              summary.passed,
              summary.archived,
              summary.failed,
          )
        : copy.value.archive.title;
});

let contextLoadSequence = 0;
watch(
    () => [props.open, props.taskUuid] as const,
    async ([isOpen, taskUuid]) => {
        if (!isOpen || !taskUuid) return;
        const sequence = ++contextLoadSequence;
        contextError.value = null;
        missionsLoading.value = true;
        try {
            const loadedProject = await loadCollectionTaskContext(taskUuid);
            if (sequence !== contextLoadSequence) return;
            project.value = loadedProject;
            const [
                loadedEpisodes,
                loadedFormats,
                loadedArchive,
                loadedMissions,
            ] = await Promise.all([
                listEpisodes(loadedProject.id),
                listFormats(),
                getArchiveState(loadedProject.id),
                listProjectMissions(loadedProject.id),
            ]);
            if (sequence !== contextLoadSequence) return;
            episodes.value = loadedEpisodes;
            checkedIndexes.value = loadedEpisodes.map(
                (episode) => episode.episode_index,
            );
            availableFormats.value = loadedFormats.filter(
                (item) => item.can_export,
            );
            archiveState.value = loadedArchive;
            missionUuid.value = loadedArchive.mission_uuid;
            missions.value = loadedMissions.missions;
            missionsLoading.value = false;
        } catch (error) {
            if (sequence === contextLoadSequence) {
                contextError.value = (error as Error).message;
                missionsLoading.value = false;
            }
        }
    },
    { immediate: true },
);

function toggleAllEpisodes(checked: boolean) {
    checkedIndexes.value = checked
        ? episodes.value.map((episode) => episode.episode_index)
        : [];
}

async function handleExport() {
    if (!project.value || exportIndexes.value.length === 0) return;
    exportPending.value = true;
    exportError.value = null;
    exportResult.value = null;
    try {
        exportResult.value = await exportDataset(
            project.value.id,
            exportIndexes.value,
            exportFormat.value,
            exportOutputDir.value,
        );
    } catch (error) {
        exportError.value = (error as Error).message;
    } finally {
        exportPending.value = false;
    }
}

async function handleMontage() {
    const [firstIndex] = checkedIndexes.value;
    if (!project.value || firstIndex === undefined) return;
    montagePending.value = true;
    exportError.value = null;
    montageUrl.value = null;
    try {
        const result = await createMontage(project.value.id, firstIndex);
        montageUrl.value = apiUrl(result.montage_url);
    } catch (error) {
        exportError.value = (error as Error).message;
    } finally {
        montagePending.value = false;
    }
}

async function saveMission() {
    if (!project.value || !missionUuid.value) return;
    missionSaving.value = true;
    archiveError.value = null;
    try {
        const result = await setArchiveMission(
            project.value.id,
            missionUuid.value,
        );
        missionUuid.value = result.mission_uuid;
        archiveState.value = {
            ...(archiveState.value ?? {
                dataset_name: result.dataset_name,
                items: [],
                summary: {
                    passed: 0,
                    archived: 0,
                    failed: 0,
                },
            }),
            mission_uuid: result.mission_uuid,
        } as ArchiveState;
    } catch (error) {
        archiveError.value = (error as Error).message;
    } finally {
        missionSaving.value = false;
    }
}

async function handleArchive() {
    if (
        !project.value ||
        !missionUuid.value ||
        checkedIndexes.value.length === 0
    ) {
        return;
    }
    archivePending.value = true;
    archiveError.value = null;
    lastArchiveRun.value = null;
    try {
        const result = await archiveEpisodes(
            project.value.id,
            checkedIndexes.value,
            missionUuid.value,
        );
        lastArchiveRun.value = result.results;
        archiveState.value = await getArchiveState(project.value.id);
    } catch (error) {
        archiveError.value = (error as Error).message;
    } finally {
        archivePending.value = false;
    }
}
</script>

<style>
.quality-inspection-drawer .ant-drawer-content {
    max-width: 100vw;
    display: flex;
    flex-direction: column;
}

.quality-inspection-drawer .ant-drawer-body {
    display: flex;
    flex-direction: column;
    padding: 0;
    flex: 1;
    min-height: 0;
    overflow: hidden;
}

.quality-inspection-drawer .rds-module {
    display: flex;
    flex-direction: column;
    height: 100%;
    min-height: 0;
    overflow: hidden;
}

.quality-inspection-drawer .rds-module .quality-page {
    flex: 1;
    min-height: 0;
    padding: 12px 16px 16px;
    overflow: hidden;
}

.quality-inspection-drawer .rds-module .quality-page .episode-detail,
.quality-inspection-drawer
    .rds-module
    .quality-page
    .viewer-panel
    > .export-panel,
.quality-inspection-drawer
    .rds-module
    .quality-page
    .viewer-panel
    > .archive-panel,
.quality-inspection-drawer
    .rds-module
    .quality-page
    .viewer-panel
    > .export-result {
    display: none;
}

.quality-inspection-drawer .rds-module .quality-page .workspace {
    flex: 1;
    height: auto;
    min-height: 0;
}

.quality-inspection-drawer .rds-module .quality-page .viewer-stage {
    flex: 1;
    height: auto;
    min-height: 0;
    overflow: auto;
}

.quality-inspection-drawer__footer {
    display: flex;
    align-items: center;
    justify-content: flex-end;
    gap: 8px;
    min-height: 44px;
    padding: 6px 16px;
    border-top: 1px solid #e5e7eb;
    background: #ffffff;
}

.quality-inspection-drawer__footer-status,
.quality-inspection-drawer__footer-error {
    margin-right: auto;
    color: #868e96;
    font-size: 12px;
}

.quality-inspection-drawer__footer-error {
    color: #cf1322;
}

.quality-inspection-drawer__loading {
    display: flex;
    align-items: center;
    justify-content: center;
    min-height: 320px;
}

.quality-inspection-drawer__modal .ant-modal-body {
    padding: 0;
}

.quality-inspection-drawer__modal .export-panel,
.quality-inspection-drawer__modal .archive-panel {
    border-bottom: 0;
}

.quality-inspection-drawer__episode-checks {
    display: flex;
    flex-direction: column;
    gap: 8px;
    padding: 12px 18px;
    border-bottom: 1px solid #dee2e6;
    background: #f3f4f6;
}

.quality-inspection-drawer__mission {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 12px 18px;
    border-bottom: 1px solid #dee2e6;
    background: #f3f4f6;
}

.quality-inspection-drawer__mission-label {
    flex: 0 0 auto;
    color: #868e96;
    font-size: 11px;
    font-weight: 850;
}

.quality-inspection-drawer__mission .ant-select {
    flex: 1;
    min-width: 0;
}

.quality-inspection-drawer__export-result {
    margin: 0;
    padding: 9px 18px;
    border-top: 1px solid #a5d6a7;
    background: #e8f5e9;
    color: #2e7d32;
    font-size: 11px;
    overflow-wrap: anywhere;
}
</style>

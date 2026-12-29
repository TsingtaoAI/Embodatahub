<template>
    <Card size="small" :title="o.title">
        <Space direction="vertical" size="middle" style="width: 100%">
            <Card size="small" :title="o.registryTitle">
                <Space direction="vertical" size="small" style="width: 100%">
                    <Alert
                        v-if="operators.error.value"
                        type="error"
                        :title="operators.error.value.message"
                    />
                    <Table
                        :columns="operatorColumns"
                        :data-source="operatorRows"
                        :loading="operators.isPending.value"
                        :pagination="false"
                        row-key="key"
                        size="small"
                    >
                        <template #bodyCell="{ column, record }">
                            <template v-if="column.key === 'active'">
                                <Tag
                                    :color="record.active ? 'green' : 'default'"
                                    >{{
                                        record.active ? o.active : o.inactive
                                    }}</Tag
                                >
                            </template>
                            <template v-else-if="column.key === 'action'">
                                <Button
                                    size="small"
                                    @click="operatorAction = record"
                                >
                                    {{
                                        record.active
                                            ? o.deactivate
                                            : o.activate
                                    }}
                                </Button>
                            </template>
                            <template
                                v-else-if="column.key === 'manifest_complete'"
                            >
                                {{
                                    record.manifest_complete
                                        ? o.complete
                                        : o.incomplete
                                }}
                            </template>
                        </template>
                    </Table>
                    <Empty
                        v-if="operators.data.value && operatorRows.length === 0"
                        :description="o.noOperators"
                    />
                    <TextArea
                        v-model:value="manifestJson"
                        :rows="5"
                        :aria-label="o.manifestAria"
                    />
                    <Button :loading="registering" @click="registerOperator">{{
                        o.registerManifest
                    }}</Button>
                    <Alert
                        v-if="operatorError"
                        type="error"
                        :title="operatorError"
                    />
                    <Alert
                        v-if="operatorNotice"
                        type="success"
                        :title="operatorNotice"
                    />
                </Space>
            </Card>

            <Card size="small" :title="o.signalsTitle">
                <Space direction="vertical" size="small" style="width: 100%">
                    <Descriptions
                        bordered
                        size="small"
                        :column="1"
                        :items="motioncoreItems"
                    />
                    <Alert
                        v-if="
                            motioncore.error.value ||
                            episodeMotioncore.error.value
                        "
                        type="error"
                        :title="
                            motioncore.error.value?.message ??
                            episodeMotioncore.error.value?.message
                        "
                    />
                    <Table
                        v-if="registeredSignals.length > 0"
                        :columns="signalColumns"
                        :data-source="registeredSignals"
                        :pagination="false"
                        row-key="name"
                        size="small"
                    />
                    <p>
                        {{
                            o.signalImportHeading(
                                token(importedModeRaw),
                                importedCount,
                            )
                        }}
                        <Tag v-if="importedModeRaw === 'mock'" color="gold">{{
                            o.mockBadge
                        }}</Tag>
                    </p>
                    <Table
                        v-if="importedLineageRows.length > 0"
                        :columns="lineageColumns"
                        :data-source="importedLineageRows"
                        :pagination="false"
                        row-key="key"
                        size="small"
                    />
                    <Alert
                        v-if="motionError"
                        type="error"
                        :title="motionError"
                    />
                    <TextArea
                        v-model:value="importJson"
                        :rows="6"
                        :aria-label="o.importAria"
                    />
                    <Button
                        :disabled="
                            !props.episodeIndex && props.episodeIndex !== 0
                        "
                        @click="importOpen = true"
                    >
                        {{ o.importButton }}
                    </Button>
                    <Alert
                        v-if="importError"
                        type="error"
                        :title="importError"
                    />
                    <Alert
                        v-if="importNotice"
                        type="success"
                        :title="importNotice"
                    />
                </Space>
            </Card>
        </Space>
        <Modal
            :open="operatorAction !== null"
            :title="o.operatorModalTitle(Boolean(operatorAction?.active))"
            :confirm-loading="operatorBusy"
            @ok="confirmOperatorAction"
            @cancel="operatorAction = null"
        >
            <p>
                {{ operatorAction?.operator_id }}@{{ operatorAction?.version }}
            </p>
        </Modal>
        <Modal
            :open="importOpen"
            :title="o.importModalTitle"
            :confirm-loading="importing"
            @ok="confirmImport"
            @cancel="importOpen = false"
        >
            <p>{{ o.importModalBody(String(episodeIndex)) }}</p>
        </Modal>
    </Card>
</template>

<script setup lang="ts">
import { useQuery, useQueryClient } from '@tanstack/vue-query';
import {
    Alert,
    Button,
    Card,
    Descriptions,
    Empty,
    Modal,
    Space,
    Table,
    Tag,
    TextArea,
} from 'antdv-next';
import { computed, ref } from 'vue';
import {
    getArchiveEvidence,
    getEpisodeMotionCoreSignals,
    getMotionCoreRuntime,
    importMotionCoreSignals,
    listAnnotationOperators,
    listMotionCoreSignals,
    registerAnnotationOperator,
    setAnnotationOperatorActive,
} from '../../api';
import { translations, type Translation } from '../../i18n';
import {
    localizeQualityReason,
    localizeQualityToken,
} from '../../i18n/quality';

const props = defineProps<{
    projectId: string;
    episodeIndex: number;
    copy?: Translation;
}>();
const copy = computed(() => props.copy ?? translations.en);
const q = computed(() => copy.value.qualityPanels);
const o = computed(() => q.value.operator);
const locale = computed<'en' | 'zh'>(() =>
    copy.value.locale === 'zh' ? 'zh' : 'en',
);

function token(value: string | null | undefined): string {
    return localizeQualityToken(locale.value, value);
}

function reasonText(value: string | null | undefined): string {
    return localizeQualityReason(locale.value, value);
}

const queryClient = useQueryClient();
const operators = useQuery({
    queryKey: computed(() => ['annotation-operators', props.projectId]),
    queryFn: ({ signal }) => listAnnotationOperators(props.projectId, signal),
});
const motioncore = useQuery({
    queryKey: computed(() => ['motioncore-signals', props.projectId]),
    queryFn: ({ signal }) => listMotionCoreSignals(props.projectId, signal),
});
const motioncoreRuntime = useQuery({
    queryKey: computed(() => ['motioncore-runtime', props.projectId]),
    queryFn: ({ signal }) => getMotionCoreRuntime(props.projectId, signal),
});
const archiveEvidence = useQuery({
    queryKey: computed(() => [
        'archive-evidence',
        props.projectId,
        props.episodeIndex,
    ]),
    queryFn: ({ signal }) =>
        getArchiveEvidence(props.projectId, props.episodeIndex, signal),
});
const episodeMotioncore = useQuery({
    queryKey: computed(() => [
        'motioncore-episode',
        props.projectId,
        props.episodeIndex,
    ]),
    queryFn: ({ signal }) =>
        getEpisodeMotionCoreSignals(
            props.projectId,
            props.episodeIndex,
            signal,
        ),
});
const manifestJson = ref('');
const importJson = ref('');
const operatorError = ref<string | null>(null);
const operatorNotice = ref<string | null>(null);
const motionError = ref<string | null>(null);
const importError = ref<string | null>(null);
const importNotice = ref<string | null>(null);
const operatorAction = ref<Record<string, any> | null>(null);
const operatorBusy = ref(false);
const registering = ref(false);
const importOpen = ref(false);
const importing = ref(false);

const operatorRows = computed(() => {
    const groups = operators.data.value?.operators ?? [];
    return groups.flatMap((group) =>
        Object.entries(
            (group.versions ?? {}) as Record<string, Record<string, any>>,
        ).map(([version, item]) => ({
            key: `${group.operator_id}@${version}`,
            operator_id: group.operator_id,
            version,
            active: Boolean(item.active),
            manifest_complete: Boolean(item.manifest_complete),
            capabilities: JSON.stringify(
                item.capabilities ?? item.manifest?.capabilities ?? {},
            ),
            manifest: JSON.stringify(item.manifest ?? {}),
        })),
    );
});
const registeredSignals = computed(() => motioncore.data.value?.signals ?? []);
const importedSignals = computed(
    () => episodeMotioncore.data.value?.signals ?? {},
);
const importedModeRaw = computed(() =>
    String(episodeMotioncore.data.value?.mode ?? 'not recorded'),
);
const importedCount = computed(() => Object.keys(importedSignals.value).length);
const importedLineageRows = computed(() => {
    const lineage = episodeMotioncore.data.value?.lineage ?? {};
    return [
        [o.value.lineage.remoteTask, lineage.remote_task_id],
        [o.value.lineage.artifact, lineage.artifact_id],
        [o.value.lineage.provenanceRef, lineage.provenance_ref],
        [o.value.lineage.provenanceSha, lineage.provenance_hash],
    ]
        .filter(([, value]) => typeof value === 'string' && value.length > 0)
        .map(([label, value]) => ({ key: label, label, value }));
});
const runtimeSummary = computed(() => {
    if (motioncoreRuntime.isPending.value) return o.value.runtime.checking;
    if (motioncoreRuntime.error.value)
        return o.value.runtime.unavailable(
            motioncoreRuntime.error.value.message,
        );
    const data = motioncoreRuntime.data.value;
    if (!data) return o.value.runtime.unavailable(o.value.runtime.noResponse);
    const reason = data.reason ? ` (${reasonText(data.reason)})` : '';
    return `${token(String(data.mode ?? 'unavailable'))} · ${token(String(data.status ?? 'unavailable'))}${reason}`;
});
const endpointSummary = computed(() => {
    if (motioncoreRuntime.isPending.value) return o.value.runtime.checking;
    if (motioncoreRuntime.error.value) return token('unavailable');
    const data = motioncoreRuntime.data.value;
    if (!data) return o.value.runtime.unavailable(o.value.runtime.noResponse);
    const flags = o.value.endpointFlags;
    return [
        data.endpoint_configured
            ? flags.endpointConfigured
            : flags.endpointNotConfigured,
        data.credential_configured
            ? flags.credentialConfigured
            : flags.credentialNotConfigured,
        data.protocol_confirmed
            ? flags.protocolConfirmed
            : flags.protocolUnconfirmed,
    ].join(' · ');
});
const taskSummary = computed(() => {
    if (motioncoreRuntime.isPending.value) return o.value.runtime.checking;
    if (motioncoreRuntime.error.value) {
        return o.value.runtime.unavailable(
            motioncoreRuntime.error.value.message,
        );
    }
    const tasks = motioncoreRuntime.data.value?.tasks ?? [];
    if (tasks.length === 0) return o.value.runtime.noTasks;
    return tasks
        .map((task) => {
            const transport = task.transport_error;
            const failure = transport ?? task.error;
            const failureLabel =
                failure && typeof failure === 'object'
                    ? o.value.taskFailure(
                          String(
                              failure.kind ??
                                  failure.message ??
                                  (locale.value === 'zh'
                                      ? '已记录'
                                      : 'recorded'),
                          ),
                      )
                    : '';
            const cancellation = task.cancellation;
            const cancellationLabel =
                cancellation && typeof cancellation === 'object'
                    ? o.value.taskCancellation(
                          String(
                              cancellation.actor ??
                                  (locale.value === 'zh'
                                      ? '已记录'
                                      : 'recorded'),
                          ),
                          String(cancellation.reason ?? ''),
                      )
                    : '';
            return `${task.client_task_id} ${token(String(task.state ?? 'unavailable'))}${failureLabel}${cancellationLabel}`;
        })
        .join('; ');
});
const archiveSummary = computed(() => {
    if (archiveEvidence.isPending.value) return o.value.runtime.checking;
    if (archiveEvidence.error.value) {
        return o.value.runtime.unavailable(archiveEvidence.error.value.message);
    }
    const data = archiveEvidence.data.value;
    if (!data) return token('unavailable');
    const motioncoreMember = (data.members ?? []).find(
        (member) => member.role === 'motioncore',
    );
    const status = token(String(data.bundle_status ?? 'unavailable'));
    return motioncoreMember
        ? o.value.runtime.motioncoreMember(
              status,
              Boolean(motioncoreMember.valid),
          )
        : o.value.runtime.noMotioncoreMember(status);
});
const motioncoreItems = computed(() => [
    {
        key: 'mode',
        label: o.value.items.resolvedMode,
        content: runtimeSummary.value,
    },
    {
        key: 'endpoint',
        label: o.value.items.endpointAvailability,
        content: endpointSummary.value,
    },
    {
        key: 'recorded-mode',
        label: o.value.items.recordedSignalMode,
        content: token(importedModeRaw.value),
    },
    {
        key: 'task',
        label: o.value.items.taskStatus,
        content: taskSummary.value,
    },
    {
        key: 'archive',
        label: o.value.items.productionArchiveState,
        content: archiveSummary.value,
    },
]);
const operatorColumns = computed(() => [
    {
        title: o.value.columns.operator,
        dataIndex: 'operator_id',
        key: 'operator_id',
    },
    { title: o.value.columns.version, dataIndex: 'version', key: 'version' },
    { title: o.value.columns.active, dataIndex: 'active', key: 'active' },
    {
        title: o.value.columns.manifest,
        dataIndex: 'manifest_complete',
        key: 'manifest_complete',
    },
    {
        title: o.value.columns.capabilities,
        dataIndex: 'capabilities',
        key: 'capabilities',
    },
    { title: o.value.columns.action, key: 'action' },
]);
const signalColumns = computed(() => [
    { title: o.value.columns.signal, dataIndex: 'name', key: 'name' },
    { title: o.value.columns.type, dataIndex: 'value_type', key: 'value_type' },
    {
        title: o.value.columns.derivation,
        dataIndex: 'derivation',
        key: 'derivation',
    },
]);
const lineageColumns = computed(() => [
    { title: o.value.columns.importEvidence, dataIndex: 'label', key: 'label' },
    { title: o.value.columns.value, dataIndex: 'value', key: 'value' },
]);

async function registerOperator() {
    operatorError.value = null;
    operatorNotice.value = null;
    registering.value = true;
    try {
        await registerAnnotationOperator(
            props.projectId,
            JSON.parse(manifestJson.value),
        );
        manifestJson.value = '';
        operatorNotice.value = o.value.manifestRegistered;
        await queryClient.invalidateQueries({
            queryKey: ['annotation-operators', props.projectId],
        });
    } catch (error) {
        operatorError.value =
            error instanceof Error ? error.message : String(error);
    } finally {
        registering.value = false;
    }
}

async function confirmOperatorAction() {
    const target = operatorAction.value;
    if (!target) return;
    operatorBusy.value = true;
    operatorError.value = null;
    try {
        await setAnnotationOperatorActive(
            props.projectId,
            target.operator_id,
            target.version,
            !target.active,
        );
        operatorNotice.value = o.value.operatorUpdated(
            `${target.operator_id}@${target.version}`,
        );
        operatorAction.value = null;
        await queryClient.invalidateQueries({
            queryKey: ['annotation-operators', props.projectId],
        });
    } catch (error) {
        operatorError.value =
            error instanceof Error ? error.message : String(error);
    } finally {
        operatorBusy.value = false;
    }
}

async function confirmImport() {
    importing.value = true;
    importError.value = null;
    importNotice.value = null;
    try {
        const payload = JSON.parse(importJson.value) as Record<string, unknown>;
        await importMotionCoreSignals(props.projectId, {
            ...payload,
            episode_index: props.episodeIndex,
        });
        importJson.value = '';
        importOpen.value = false;
        importNotice.value = o.value.signalsImported;
        await queryClient.invalidateQueries({
            queryKey: [
                'motioncore-episode',
                props.projectId,
                props.episodeIndex,
            ],
        });
    } catch (error) {
        importError.value =
            error instanceof Error ? error.message : String(error);
    } finally {
        importing.value = false;
    }
}
</script>

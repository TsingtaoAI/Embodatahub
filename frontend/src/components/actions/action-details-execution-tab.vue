<template>
    <div class="q-pa-md">
        <div class="row q-col-gutter-md">
            <!-- State Info -->
            <div class="col-6">
                <AppInput
                    :label="$t('common.status')"
                    :model-value="
                        actionStateLabelMap[action.state] ?? action.state
                    "
                    readonly
                >
                    <template
                        v-if="
                            action.state === ActionState.PROCESSING ||
                            action.state === ActionState.STARTING
                        "
                        #append
                    >
                        <q-spinner color="primary" size="1em" />
                    </template>
                </AppInput>
            </div>
            <div class="col-6">
                <AppInput
                    :label="$t('action.stateCause')"
                    :model-value="action.stateCause || 'N/A'"
                    readonly
                />
            </div>

            <!-- Execution Info -->
            <div class="col-6">
                <template
                    v-if="action.triggerSource === ActionTriggerSource.MANUAL"
                >
                    <AppInput
                        :label="$t('action.submitter')"
                        :model-value="action.creator?.name"
                        readonly
                    />
                </template>
                <template v-else>
                    <AppInput
                        :label="$t('trigger.triggeredBy')"
                        :model-value="triggerSourceLabel"
                        readonly
                    >
                        <template #append>
                            <q-btn
                                flat
                                round
                                dense
                                icon="sym_o_open_in_new"
                                color="grey-7"
                                @click.stop="goToTriggers"
                            >
                                <q-tooltip>{{ $t('action.gotoTriggers') }}</q-tooltip>
                            </q-btn>
                        </template>
                    </AppInput>
                </template>
            </div>
            <div class="col-6">
                <AppInput
                    :label="$t('action.submittedAt')"
                    :model-value="
                        action.createdAt ? formatDate(action.createdAt) : 'N/A'
                    "
                    readonly
                />
            </div>
            <div class="col-6">
                <AppInput
                    :label="$t('action.lastUpdatedAt')"
                    :model-value="
                        action.updatedAt ? formatDate(action.updatedAt) : 'N/A'
                    "
                    readonly
                />
            </div>
            <div class="col-6">
                <ActionRuntime :action="action" />
            </div>
            <div class="col-6">
                <AppInput
                    :label="$t('action.projectMission')"
                    :model-value="`${action.mission?.project?.name} / ${action.mission?.name}`"
                    readonly
                >
                    <template #append>
                        <q-btn
                            flat
                            round
                            dense
                            icon="sym_o_open_in_new"
                            color="grey-7"
                            @click.stop="openMission"
                        >
                            <q-tooltip>{{ $t('action.gotoMissions') }}</q-tooltip>
                        </q-btn>
                    </template>
                </AppInput>
            </div>

            <div class="col-12">
                <q-separator class="q-my-sm" />
            </div>

            <!-- Artifacts -->
            <div class="col-12">
                <div class="text-h6 q-mb-sm">
                    {{ $t('action.artifactFiles') }}
                    <span class="text-caption text-grey-6 q-ml-sm">
                        {{ $t('action.artifactsRetention') }}
                    </span>
                </div>
                <div class="row items-center q-gutter-x-md">
                    <q-btn
                        v-if="action.artifacts === ArtifactState.UPLOADED"
                        :label="$t('action.downloadArtifacts')"
                        unelevated
                        class="bg-button-secondary text-on-color"
                        icon="sym_o_download"
                        :disable="isExpired"
                        @click="openArtifact"
                    >
                        <q-tooltip v-if="isExpired">
                            {{ $t('action.artifactsRetentionLong') }}
                        </q-tooltip>
                    </q-btn>
                    <div v-else class="text-grey-7">
                        {{ artifactStateText }}
                    </div>
                    <div
                        v-if="action.artifactSize"
                        class="text-caption text-grey-7"
                    >
                        {{ formatBytes(action.artifactSize) }}
                    </div>
                </div>
                <div v-if="showArtifactTree" class="q-mt-md">
                    <ArtifactFileTree :files="action.artifactFiles || []" />
                </div>
            </div>

            <div class="col-12">
                <q-separator class="q-my-sm" />
            </div>

            <!-- Technical Details -->
            <div class="col-12 text-h6">{{ $t('action.techDetails') }}</div>

            <div class="col-6">
                <AppInput
                    :label="$t('action.dockerImage')"
                    :model-value="action.template.imageName"
                    readonly
                >
                    <template v-if="dockerHubUrl" #append>
                        <q-btn
                            flat
                            round
                            dense
                            icon="sym_o_open_in_new"
                            color="grey-7"
                            @click.stop="openDockerHub"
                        >
                            <q-tooltip>{{ $t('action.viewOnDockerHub') }}</q-tooltip>
                        </q-btn>
                    </template>
                </AppInput>
            </div>

            <div class="col-6">
                <AppInput
                    :label="$t('action.imageId')"
                    :model-value="action.image.sha || 'N/A'"
                    readonly
                >
                    <template v-if="action.image.sha" #append>
                        <q-btn
                            flat
                            round
                            dense
                            icon="sym_o_content_copy"
                            color="grey-7"
                            @click.stop="copyImageSha"
                        >
                            <q-tooltip>{{ $t('action.copyImageId') }}</q-tooltip>
                        </q-btn>
                        <q-btn
                            flat
                            round
                            dense
                            icon="sym_o_help"
                            color="grey-7"
                        >
                            <q-tooltip>
                                {{ $t('action.imageIdHint') }}
                            </q-tooltip>
                        </q-btn>
                    </template>
                </AppInput>
            </div>
            <div class="col-6">
                <AppInput
                    :label="$t('action.imageSource')"
                    :model-value="
                        action.image.source
                            ? action.image.source === ImageSource.PULLED
                                ? $t('action.pullFromRegistry')
                                : action.image.source ===
                                    ImageSource.LOCALLY_BUILT
                                  ? $t('action.buildLocalOverwrite')
                                  : action.image.source ===
                                      ImageSource.LOCALLY_BUILT_LOCAL_ONLY
                                    ? $t('action.buildLocalOnly')
                                    : $t('action.localCache')
                            : 'N/A'
                    "
                    readonly
                >
                    <template #append>
                        <q-btn
                            v-if="
                                action.image.source === ImageSource.CACHED ||
                                action.image.source ===
                                    ImageSource.LOCALLY_BUILT ||
                                action.image.source ===
                                    ImageSource.LOCALLY_BUILT_LOCAL_ONLY
                            "
                            flat
                            round
                            dense
                            icon="sym_o_info"
                            color="grey-7"
                        >
                            <q-tooltip>
                                <div
                                    v-if="
                                        action.image.source ===
                                        ImageSource.CACHED
                                    "
                                >
                                    {{ $t('action.imageInSync') }}
                                    <div v-if="action.image.localCreatedAt">
                                        {{ $t('action.localBuildTimePrefix') }}
                                        {{
                                            formatDate(
                                                action.image.localCreatedAt,
                                            )
                                        }}
                                    </div>
                                    <div v-if="action.image.remoteCreatedAt">
                                        {{ $t('action.remoteBuildTimePrefix') }}
                                        {{
                                            formatDate(
                                                action.image.remoteCreatedAt,
                                            )
                                        }}
                                    </div>
                                </div>
                                <div
                                    v-else-if="
                                        action.image.source ===
                                        ImageSource.LOCALLY_BUILT
                                    "
                                >
                                    <div>{{ $t('action.imageLocalNewer') }}</div>
                                    <div v-if="action.image.localCreatedAt">
                                        {{ $t('action.localBuildTimePrefix') }}
                                        {{
                                            formatDate(
                                                action.image.localCreatedAt,
                                            )
                                        }}
                                    </div>
                                    <div v-if="action.image.remoteCreatedAt">
                                        {{ $t('action.remoteBuildTimePrefix') }}
                                        {{
                                            formatDate(
                                                action.image.remoteCreatedAt,
                                            )
                                        }}
                                    </div>
                                </div>
                                <div
                                    v-else-if="
                                        action.image.source ===
                                        ImageSource.LOCALLY_BUILT_LOCAL_ONLY
                                    "
                                >
                                    <div>
                                        {{ $t('action.imageLocalOnly') }}
                                    </div>
                                    <div v-if="action.image.localCreatedAt">
                                        {{ $t('action.localBuildTimePrefix') }}
                                        {{
                                            formatDate(
                                                action.image.localCreatedAt,
                                            )
                                        }}
                                    </div>
                                </div>
                            </q-tooltip>
                        </q-btn>
                    </template>
                </AppInput>
            </div>

            <div class="col-6">
                <AppInput
                    :label="$t('action.imageDigest')"
                    :model-value="action.image.repoDigests?.[0] || 'N/A'"
                    readonly
                >
                    <template v-if="action.image.repoDigests?.[0]" #append>
                        <q-btn
                            flat
                            round
                            dense
                            icon="sym_o_content_copy"
                            color="grey-7"
                            @click.stop="copyRepoDigest"
                        >
                            <q-tooltip>{{ $t('action.copyImageDigest') }}</q-tooltip>
                        </q-btn>
                        <q-btn
                            flat
                            round
                            dense
                            icon="sym_o_help"
                            color="grey-7"
                        >
                            <q-tooltip>
                                {{ $t('action.imageDigestHint') }}
                            </q-tooltip>
                        </q-btn>
                    </template>
                </AppInput>
            </div>

            <div class="col-6">
                <AppInput
                    :label="$t('action.cpuModel')"
                    :model-value="action.worker?.cpuModel || 'N/A'"
                    readonly
                />
            </div>
            <div class="col-6">
                <AppInput
                    :label="$t('action.hostname')"
                    :model-value="action.worker?.hostname || 'N/A'"
                    readonly
                />
            </div>
        </div>
    </div>
</template>

<script setup lang="ts">
import { useI18n } from 'vue-i18n';
import type { ActionDto } from '@rslstudio/api-dto/types/actions/action.dto';
import {
    ActionState,
    ActionTriggerSource,
    ArtifactState,
    ImageSource,
} from '@rslstudio/shared';
import ActionRuntime from 'components/actions/action-runtime.vue';
import ArtifactFileTree from 'components/actions/artifact-file-tree.vue';
import AppInput from 'components/common/app-input.vue';
import { copyToClipboard } from 'quasar';
import ROUTES from 'src/router/routes';
import { actionStateLabelMap } from 'src/services/generic';
import { computed } from 'vue';
import { useRouter } from 'vue-router';

const { t } = useI18n();

const props = defineProps<{ action: ActionDto }>();
const $router = useRouter();

const triggerSourceLabel = computed(() => {
    switch (props.action.triggerSource) {
        case ActionTriggerSource.CRON: {
            return t('trigger.schedule');
        }
        case ActionTriggerSource.WEBHOOK: {
            return 'Webhook';
        }
        case ActionTriggerSource.FILE_EVENT: {
            return t('trigger.fileEvent');
        }
        default: {
            return t('trigger.triggers');
        }
    }
});

const goToTriggers = async (): Promise<void> => {
    await $router.push({
        name: ROUTES.ACTION.routeName,
        query: { tab: 'triggers' },
    });
};

const formatDate = (d: string | Date) => new Date(d).toLocaleString();

const formatBytes = (bytes: number, decimals = 2) => {
    if (!(bytes satisfies number)) return '0 Bytes';

    const k = 1024;
    const dm = Math.max(decimals, 0);
    const sizes = [
        'Bytes',
        'KiB',
        'MiB',
        'GiB',
        'TiB',
        'PiB',
        'EiB',
        'ZiB',
        'YiB',
    ];

    const index = Math.floor(Math.log(bytes) / Math.log(k));

    // eslint-disable-next-line @typescript-eslint/restrict-template-expressions
    return `${Number.parseFloat((bytes / Math.pow(k, index)).toFixed(dm))} ${sizes[index]}`;
};

const artifactStateText = computed(() => {
    if (props.action.state === ActionState.UNPROCESSABLE) {
        return t('action.unprocessableNoArtifacts');
    }

    switch (props.action.artifacts) {
        case ArtifactState.UPLOADING: {
            return t('action.uploading');
        }
        case ArtifactState.ERROR: {
            return t('action.artifactUploadFailed');
        }
        case ArtifactState.AWAITING_ACTION: {
            return t('action.waitingToFinish');
        }
        default: {
            return 'N/A';
        }
    }
});

const showArtifactTree = computed(() => {
    if (!props.action.artifactFiles || props.action.artifactFiles.length === 0)
        return false;

    // In case where an empty out folder is the only artifact,
    // we should not display the artifact tree
    return !(
        props.action.artifactFiles.length === 1 &&
        (props.action.artifactFiles[0] === 'out' ||
            props.action.artifactFiles[0] === 'out/')
    );
});

const isExpired = computed(() => {
    // eslint-disable-next-line @typescript-eslint/no-unnecessary-condition
    if (!props.action.createdAt) return false;
    const created = new Date(props.action.createdAt);
    const now = new Date();
    // 3 months ago
    const threeMonthsAgo = new Date(now.setMonth(now.getMonth() - 3));
    return created < threeMonthsAgo;
});

const openArtifact = (): void => {
    if (props.action.artifactUrl) {
        window.open(props.action.artifactUrl, '_blank');
    }
};

const openMission = async (): Promise<void> => {
    await $router.push({
        name: ROUTES.FILES.routeName,
        params: {
            projectUuid: props.action.mission.project.uuid,
            missionUuid: props.action.mission.uuid,
        },
    });
};

const openDockerHub = () => {
    if (dockerHubUrl.value) {
        window.open(dockerHubUrl.value, '_blank');
    }
};

const dockerHubUrl = computed(() => {
    const image = props.action.template.imageName;
    if (
        image.includes('localhost') ||
        image.includes(':5000') ||
        image.includes('ghcr.io')
    )
        return '';

    const parts = image.split('/');
    if (parts.length === 1 && parts[0]) {
        // Official image, e.g. "ubuntu" -> https://hub.docker.com/_/ubuntu
        // eslint-disable-next-line @typescript-eslint/restrict-template-expressions
        return `https://hub.docker.com/_/${parts[0].split(':')[0]}`;
    }
    if (parts.length === 2 && parts[0] && parts[1]) {
        // User image, e.g. "rslethz/kleinkram" -> https://hub.docker.com/r/rslethz/kleinkram
        // eslint-disable-next-line @typescript-eslint/restrict-template-expressions
        return `https://hub.docker.com/r/${parts[0]}/${parts[1].split(':')[0]}`;
    }
    return '';
});

const copyImageSha = () => {
    void copyToClipboard(props.action.image.sha || '');
};

const copyRepoDigest = () => {
    // eslint-disable-next-line @typescript-eslint/no-unnecessary-condition
    void copyToClipboard(props.action.image.repoDigests?.[0] ?? '');
};
</script>

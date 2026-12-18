<template>
    <div class="q-pa-lg settings-page">
        <div class="text-h6">{{ t('settings.title') }}</div>

        <q-tabs
            v-model="tab"
            align="left"
            active-color="primary"
            dense
            class="text-grey settings-tabs"
        >
            <q-tab name="config" :label="t('settings.tab.config')" />
            <q-tab name="usage" :label="t('settings.tab.usage')" />
        </q-tabs>

        <template v-if="tab === 'config'">
            <div class="text-caption text-grey-7 q-mb-lg">
                {{ t('settings.subtitle') }}
            </div>

            <div v-if="isLoading" class="row items-center q-gutter-sm text-grey-7">
                <q-spinner size="20px" />
                <span>{{ t('settings.loading') }}</span>
            </div>

            <div v-else-if="loadError" class="text-negative row items-center q-gutter-sm">
                <span>{{ t('settings.loadFailed') }}</span>
                <q-btn
                    flat
                    dense
                    no-caps
                    color="primary"
                    :label="t('settings.reload')"
                    @click="loadAll"
                />
            </div>

            <div v-else-if="groups.length === 0" class="text-grey-7">
                {{ t('settings.empty') }}
            </div>

            <template v-else>
                <q-card
                    v-for="group in groups"
                    :key="group.id"
                    flat
                    bordered
                    class="q-mb-lg"
                >
                    <q-card-section class="q-pb-sm">
                        <div class="row items-center q-gutter-sm">
                            <div class="text-subtitle1">
                                {{ label(`settings.group.${group.id}`) }}
                            </div>
                            <q-space />
                            <template v-if="group.id === 'verification'">
                                <q-chip
                                    dense
                                    :color="group.smsAvailable ? 'green-2' : 'grey-3'"
                                    :text-color="
                                        group.smsAvailable
                                            ? 'green-10'
                                            : 'grey-7'
                                    "
                                    :icon="
                                        group.smsAvailable
                                            ? 'sym_o_check_circle'
                                            : 'sym_o_cancel'
                                    "
                                >
                                    {{ t('settings.smsAvailable') }}
                                </q-chip>
                                <q-chip
                                    dense
                                    :color="
                                        group.emailAvailable ? 'green-2' : 'grey-3'
                                    "
                                    :text-color="
                                        group.emailAvailable
                                            ? 'green-10'
                                            : 'grey-7'
                                    "
                                    :icon="
                                        group.emailAvailable
                                            ? 'sym_o_check_circle'
                                            : 'sym_o_cancel'
                                    "
                                >
                                    {{ t('settings.emailAvailable') }}
                                </q-chip>
                            </template>
                        </div>
                    </q-card-section>

                    <q-banner
                        v-if="!group.secretWritable"
                        dense
                        class="bg-orange-1 text-orange-10 q-mx-md q-mb-sm"
                    >
                        {{ t('settings.secretWritableFalse') }}
                    </q-banner>

                    <q-separator />

                    <q-card-section>
                        <template
                            v-for="section in sectionsOf(group)"
                            :key="section.part"
                        >
                            <div
                                v-if="section.part !== ''"
                                class="text-caption text-grey-7 text-uppercase q-mb-sm"
                            >
                                {{ label(`settings.section.${group.id}.${section.part}`) }}
                            </div>

                            <div
                                v-for="field in section.fields"
                                :key="field.key"
                                class="row q-col-gutter-md q-mb-md items-start"
                            >
                                <div class="col-12 col-md-5">
                                    <div class="row items-center q-gutter-xs">
                                        <span>{{ label(`settings.field.${field.key}`) }}</span>
                                        <q-badge
                                            outline
                                            :color="
                                                field.source === 'db'
                                                    ? 'primary'
                                                    : 'grey-6'
                                            "
                                            :label="t(`settings.source.${field.source}`)"
                                        />
                                        <q-badge
                                            v-if="isChanged(field)"
                                            color="orange-8"
                                            :label="t('settings.pending')"
                                        />
                                    </div>
                                    <div
                                        v-if="hint(field) !== ''"
                                        class="text-caption text-grey-7"
                                    >
                                        {{ hint(field) }}
                                    </div>
                                </div>

                                <div class="col-12 col-md-7">
                                    <template v-if="field.type === 'boolean'">
                                        <q-select
                                            dense
                                            outlined
                                            emit-value
                                            map-options
                                            :options="boolOptions"
                                            :model-value="draft[field.key] ?? ''"
                                            @update:model-value="
                                                setDraft(field.key, $event)
                                            "
                                        />
                                    </template>

                                    <template v-else-if="field.type === 'secret'">
                                        <div class="row items-center q-gutter-sm">
                                            <q-input
                                                class="col"
                                                dense
                                                outlined
                                                type="password"
                                                autocomplete="new-password"
                                                :placeholder="
                                                    secretPlaceholder(field)
                                                "
                                                :disable="
                                                    clearing[field.key] === true
                                                "
                                                :model-value="
                                                    draft[field.key] ?? ''
                                                "
                                                @update:model-value="
                                                    setDraft(field.key, $event)
                                                "
                                            />
                                            <q-btn
                                                v-if="field.hasValue"
                                                flat
                                                dense
                                                no-caps
                                                :color="
                                                    clearing[field.key] === true
                                                        ? 'primary'
                                                        : 'grey-7'
                                                "
                                                :label="t('settings.clearSecret')"
                                                @click="() => toggleClear(field)"
                                            />
                                        </div>
                                        <div
                                            v-if="clearing[field.key] === true"
                                            class="text-caption text-orange-10"
                                        >
                                            {{ t('settings.clearSecretHint') }}
                                        </div>
                                    </template>

                                    <template v-else-if="field.type === 'number'">
                                        <q-input
                                            dense
                                            outlined
                                            type="number"
                                            :model-value="draft[field.key] ?? ''"
                                            @update:model-value="
                                                setDraft(field.key, $event)
                                            "
                                        />
                                    </template>

                                    <template v-else>
                                        <q-input
                                            dense
                                            outlined
                                            :model-value="draft[field.key] ?? ''"
                                            @update:model-value="
                                                setDraft(field.key, $event)
                                            "
                                        />
                                    </template>
                                </div>
                            </div>
                        </template>
                    </q-card-section>

                    <q-separator />

                    <q-card-actions align="right">
                        <q-btn
                            flat
                            dense
                            no-caps
                            color="primary"
                            :label="t('settings.reload')"
                            :disable="saving"
                            @click="() => reloadGroup(group)"
                        />
                        <q-btn
                            unelevated
                            dense
                            no-caps
                            color="primary"
                            :label="
                                saving ? t('settings.saving') : t('settings.save')
                            "
                            :loading="saving"
                            :disable="Object.keys(changedFor(group)).length === 0"
                            @click="() => saveGroup(group)"
                        />
                    </q-card-actions>
                </q-card>

                <q-card v-if="hasVerification" flat bordered>
                    <q-card-section class="q-pb-sm">
                        <div class="text-subtitle1">
                            {{ t('settings.test.title') }}
                        </div>
                        <div class="text-caption text-grey-7">
                            {{ t('settings.test.hint') }}
                        </div>
                    </q-card-section>

                    <q-card-section class="row q-col-gutter-md items-start">
                        <div class="col-12 col-md-3">
                            <q-select
                                v-model="testChannel"
                                dense
                                outlined
                                emit-value
                                map-options
                                :label="t('settings.test.channel')"
                                :options="channelOptions"
                            />
                        </div>
                        <div class="col-12 col-md-5">
                            <q-input
                                v-model="testTarget"
                                dense
                                outlined
                                :label="t('settings.test.target')"
                                :placeholder="
                                    testChannel === 'sms'
                                        ? t('settings.test.targetSms')
                                        : t('settings.test.targetEmail')
                                "
                                @keyup.enter="sendTest"
                            />
                        </div>
                        <div class="col-12 col-md-4">
                            <q-btn
                                unelevated
                                no-caps
                                color="primary"
                                :label="
                                    cooldown > 0
                                        ? t('settings.test.wait', {
                                              seconds: cooldown,
                                          })
                                        : t('settings.test.send')
                                "
                                :loading="testSending"
                                :disable="
                                    cooldown > 0 || testTarget.trim() === ''
                                "
                                @click="sendTest"
                            />
                        </div>
                    </q-card-section>
                </q-card>
            </template>
        </template>

        <usage-log-table v-else />
    </div>
</template>

<script setup lang="ts">
import type {
    SettingsFieldDto,
    SettingsGroupDto,
} from '@rslstudio/api-dto/types/settings/settings-group.dto';
import type { VerificationChannel } from '@rslstudio/api-dto/types/verification.dto';
import UsageLogTable from 'components/usage/usage-log-table.vue';
import { useQuasar } from 'quasar';
import {
    getSettingsGroup,
    getSettingsGroups,
    testSendingChannel,
    updateSettingsGroup,
} from 'src/services/settings';
import { computed, onUnmounted, ref } from 'vue';
import { useI18n } from 'vue-i18n';

const { t, te } = useI18n();
const $q = useQuasar();

/** 后端 `/settings/verification/test` 的冷却秒数, 与 verification.service 里的常量对齐。 */
const TEST_COOLDOWN_SECONDS = 60;

/** `usage` 页签挂载时才去拉使用记录 —— 配置页不该顺带打三个管理接口。 */
const tab = ref<'config' | 'usage'>('config');

const groups = ref<SettingsGroupDto[]>([]);
const isLoading = ref(true);
const loadError = ref(false);
const saving = ref(false);

/** 输入框里的当前值(一律字符串)与加载时的值, 两者不同才算「改过」。 */
const draft = ref<Record<string, string>>({});
const initial = ref<Record<string, string>>({});
/** 密钥字段被显式标了「清除」——用来区分「没动」和「要删掉」, 光看空输入框分不出来。 */
const clearing = ref<Record<string, boolean>>({});

const testChannel = ref<VerificationChannel>('sms');
const testTarget = ref('');
const testSending = ref(false);
const cooldown = ref(0);
let cooldownTimer: ReturnType<typeof setInterval> | null = null;

const hasVerification = computed(() =>
    groups.value.some((group) => group.id === 'verification'),
);

const boolOptions = computed(() => [
    { value: '', label: t('settings.bool.unset') },
    { value: 'true', label: t('settings.bool.on') },
    { value: 'false', label: t('settings.bool.off') },
]);

const channelOptions = computed(() => [
    { value: 'sms', label: t('settings.test.channelSms') },
    { value: 'email', label: t('settings.test.channelEmail') },
]);

const parseBool = (raw: string): boolean =>
    ['true', '1', 'yes', 'on'].includes(raw.trim().toLowerCase());

/**
 * 布尔字段在 `.env` 里可能写成 `1`/`yes`/`on`, 先归一成 `true`/`false` 再进界面 ——
 * 否则「没动过」会被判成「改过」, 一保存就把环境变量的写法覆盖进库里。
 * 空串保留原样: 它表示「未显式设置」(例如 SMTP_SECURE 由端口推断)。
 */
const normalise = (field: SettingsFieldDto): string => {
    const raw = field.value ?? '';
    if (field.type !== 'boolean' || raw === '') {
        return raw;
    }
    return parseBool(raw) ? 'true' : 'false';
};

const resetDrafts = (): void => {
    const nextDraft: Record<string, string> = {};
    const nextInitial: Record<string, string> = {};
    for (const group of groups.value) {
        for (const field of group.fields) {
            // 密钥永远不以明文下发, 所以草稿从空开始: 空 = 不改。
            const value = field.type === 'secret' ? '' : normalise(field);
            nextDraft[field.key] = value;
            nextInitial[field.key] = value;
        }
    }
    draft.value = nextDraft;
    initial.value = nextInitial;
    clearing.value = {};
};

const loadAll = async (): Promise<void> => {
    isLoading.value = true;
    loadError.value = false;
    try {
        const { ids } = await getSettingsGroups();
        groups.value = await Promise.all(
            ids.map((id) => getSettingsGroup(id)),
        );
        resetDrafts();
    } catch {
        groups.value = [];
        loadError.value = true;
    } finally {
        isLoading.value = false;
    }
};

const reloadGroup = async (group: SettingsGroupDto): Promise<void> => {
    try {
        const fresh = await getSettingsGroup(group.id);
        groups.value = groups.value.map((item) =>
            item.id === group.id ? fresh : item,
        );
        resetDrafts();
    } catch {
        $q.notify({
            message: t('settings.loadFailed'),
            color: 'negative',
            position: 'top',
        });
    }
};

/** 只提交真正改过的 key: 缺席 = 不动, 空串 = 清除覆盖, 有值 = 写入。 */
const changedFor = (group: SettingsGroupDto): Record<string, string> => {
    const changed: Record<string, string> = {};
    for (const field of group.fields) {
        if (field.type === 'secret') {
            if (clearing.value[field.key] === true) {
                changed[field.key] = '';
                continue;
            }
            const typed = draft.value[field.key] ?? '';
            if (typed !== '') {
                changed[field.key] = typed;
            }
            continue;
        }
        const value = draft.value[field.key] ?? '';
        if (value !== (initial.value[field.key] ?? '')) {
            changed[field.key] = value;
        }
    }
    return changed;
};

const isChanged = (field: SettingsFieldDto): boolean => {
    if (field.type === 'secret') {
        return (
            clearing.value[field.key] === true ||
            (draft.value[field.key] ?? '') !== ''
        );
    }
    return (draft.value[field.key] ?? '') !== (initial.value[field.key] ?? '');
};

const setDraft = (key: string, value: unknown): void => {
    draft.value = {
        ...draft.value,
        [key]: value === null || value === undefined ? '' : String(value),
    };
};

const toggleClear = (field: SettingsFieldDto): void => {
    const next = clearing.value[field.key] !== true;
    clearing.value = { ...clearing.value, [field.key]: next };
    if (next) {
        setDraft(field.key, '');
    }
};

const statusOf = (error: unknown): number | undefined =>
    (error as { response?: { status?: number } }).response?.status;

const notifyError = (error: unknown, fallback: string): void => {
    const detail = (
        error as { response?: { data?: { message?: string | string[] } } }
    ).response?.data?.message;
    const message =
        typeof detail === 'string' && detail !== ''
            ? detail
            : Array.isArray(detail) && detail.length > 0
              ? detail.join('; ')
              : statusOf(error) === 403
                ? t('settings.forbidden')
                : fallback;
    $q.notify({ message, color: 'negative', position: 'top' });
};

const saveGroup = async (group: SettingsGroupDto): Promise<void> => {
    const values = changedFor(group);
    if (Object.keys(values).length === 0) {
        return;
    }
    saving.value = true;
    try {
        const updated = await updateSettingsGroup(group.id, values);
        groups.value = groups.value.map((item) =>
            item.id === group.id ? updated : item,
        );
        resetDrafts();
        $q.notify({
            message: t('settings.saved'),
            color: 'positive',
            position: 'top',
        });
    } catch (error) {
        notifyError(error, t('settings.saveFailed'));
    } finally {
        saving.value = false;
    }
};

const stopCooldown = (): void => {
    if (cooldownTimer !== null) {
        clearInterval(cooldownTimer);
        cooldownTimer = null;
    }
    cooldown.value = 0;
};

const startCooldown = (): void => {
    if (cooldownTimer !== null) {
        clearInterval(cooldownTimer);
    }
    cooldown.value = TEST_COOLDOWN_SECONDS;
    cooldownTimer = setInterval(() => {
        cooldown.value -= 1;
        if (cooldown.value <= 0) {
            stopCooldown();
        }
    }, 1000);
};

const sendTest = async (): Promise<void> => {
    const target = testTarget.value.trim();
    if (target === '' || cooldown.value > 0 || testSending.value) {
        return;
    }
    testSending.value = true;
    try {
        const result = await testSendingChannel(testChannel.value, target);
        if (result.ok) {
            $q.notify({
                message: t('settings.test.ok'),
                color: 'positive',
                position: 'top',
            });
            // 后端只在成功时占住冷却 key, 失败会立刻释放 —— 界面跟着同口径。
            startCooldown();
        } else {
            $q.notify({
                message: t('settings.test.failed', { detail: result.detail }),
                color: 'negative',
                position: 'top',
            });
        }
    } catch (error) {
        if (statusOf(error) === 429) {
            startCooldown();
            $q.notify({
                message: t('settings.test.tooOften'),
                color: 'warning',
                position: 'top',
            });
        } else {
            notifyError(error, t('settings.test.failedGeneric'));
        }
    } finally {
        testSending.value = false;
    }
};

/** 缺 key 时把 key 本身显示出来 —— 后端加了新字段而文案还没跟上时不至于空白一片。 */
const label = (key: string): string => (te(key) ? t(key) : key);

const hint = (field: SettingsFieldDto): string => {
    const key = `settings.hint.${field.key}`;
    return te(key) ? t(key) : '';
};

const secretPlaceholder = (field: SettingsFieldDto): string =>
    field.masked !== null && field.masked !== ''
        ? t('settings.secretPlaceholder', { masked: field.masked })
        : t('settings.secretPlaceholderEmpty');

/** 按 key 的第二段(`verification.sms.*` → `sms`)分小节, 免得 16 个字段排成一长条。 */
const sectionsOf = (
    group: SettingsGroupDto,
): { part: string; fields: SettingsFieldDto[] }[] => {
    const buckets = new Map<string, SettingsFieldDto[]>();
    for (const field of group.fields) {
        const part = field.key.split('.')[1] ?? '';
        const bucket = buckets.get(part) ?? [];
        bucket.push(field);
        buckets.set(part, bucket);
    }
    return [...buckets.entries()].map(([part, fields]) => ({ part, fields }));
};

onUnmounted(stopCooldown);

void loadAll();
</script>

<style scoped>
.settings-page {
    max-width: 1100px;
}

.settings-tabs {
    border-bottom: 1px solid #e0e0e0;
}
</style>

<template>
    <div class="row">
        <div style="width: 300px">
            <q-btn
                :label="$t('admin.resetS3Tags')"
                class="button-border bg-button-primary full-width"
                icon="sym_o_sell"
                flat
                @click="resetS3Tagging"
            />
            <div class="help-text q-pt-sm">
                {{ $t('admin.resetS3TagsWarning') }}
            </div>
        </div>
        <div style="width: 300px; margin-left: 20px">
            <q-btn
                :label="$t('admin.recalculateFileSizes')"
                class="button-border bg-button-primary full-width"
                icon="sym_o_expand"
                flat
                @click="resetFileSizes"
            />
            <div class="help-text q-pt-sm">
                {{ $t('admin.recalculateFileSizesWarning') }}
            </div>
        </div>

        <div style="width: 300px; margin-left: 20px">
            <q-btn
                :label="$t('admin.recalculateHashes')"
                class="button-border bg-button-primary full-width"
                icon="sym_o_fingerprint"
                flat
                @click="recalculateHashes"
            />
            <div class="help-text q-pt-sm">
                {{ $t('admin.recalculateHashesWarning') }}
            </div>
        </div>

        <div style="width: 300px; margin-left: 20px">
            <q-btn
                :label="$t('admin.reextractTopics')"
                class="button-border bg-button-primary full-width"
                icon="sym_o_topic"
                flat
                @click="reextractTopics"
            />
            <div class="help-text q-pt-sm">
                {{ $t('admin.reextractTopicsWarning') }}
            </div>
        </div>
    </div>
</template>
<script setup lang="ts">
import { useI18n } from 'vue-i18n';
import type { RecalculateHashesResponseDto } from '@rslstudio/api-dto';
import { useQuasar } from 'quasar';
import axios from 'src/api/axios';

const { t } = useI18n();

const $q = useQuasar();

async function resetS3Tagging(): Promise<void> {
    await axios.post('file/resetS3Tags');

    $q.notify({
        message: t('admin.resetS3TagsStarted'),
        color: 'positive',
        position: 'bottom',
        timeout: 2000,
    });
}

async function resetFileSizes(): Promise<void> {
    await axios.post('file/recomputeFileSizes');

    $q.notify({
        message: t('admin.recalculateFileSizesStarted'),
        color: 'positive',
        position: 'bottom',
        timeout: 2000,
    });
}

async function recalculateHashes(): Promise<void> {
    const { data } = await axios.post<RecalculateHashesResponseDto>(
        'files/maintenance/recalculate-hashes',
    );

    $q.notify({
        message: t('admin.recalculateHashesStarted', { n: data.fileCount }),
        color: 'positive',
        position: 'bottom',
        timeout: 2000,
    });
}

async function reextractTopics(): Promise<void> {
    // eslint-disable-next-line @typescript-eslint/no-unsafe-assignment
    const { data } = await axios.post('files/reextractTopics');

    $q.notify({
        // eslint-disable-next-line @typescript-eslint/no-unsafe-member-access, @typescript-eslint/restrict-template-expressions
        message: t('admin.reextractTopicsStarted', { n: data.count }),
        color: 'positive',
        position: 'bottom',
        timeout: 3000,
    });
}
</script>

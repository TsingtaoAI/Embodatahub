<template>
    <div>
        <span class="text-h5">{{ $t('action.computeResources') }}</span>
        <div class="row q-col-gutter-md q-mt-xs">
            <div class="col-6">
                <AppInput
                    v-model.number="model.cpuMemory"
                    :label="$t('action.memoryGb')"
                    type="number"
                    :readonly="readonly ?? false"
                    :required="!readonly"
                    :rules="[(val) => val != null || $t('validation.memoryRequired')]"
                >
                    <template #append>
                        <q-tooltip>{{ $t('action.needNewVersionToEdit') }}</q-tooltip>
                    </template>
                </AppInput>
            </div>

            <div class="col-6">
                <AppInput
                    v-model.number="model.cpuCores"
                    :label="$t('action.cpuCores')"
                    :readonly="readonly ?? false"
                    :required="!readonly"
                    :rules="[(val) => val != null || $t('validation.cpuCoresRequired')]"
                >
                    <template #append>
                        <q-tooltip>{{ $t('action.needNewVersionToEdit') }}</q-tooltip>
                    </template>
                </AppInput>
            </div>

            <div class="col-6">
                <AppInput
                    v-model.number="model.maxRuntime"
                    :label="$t('action.maxRuntimeHours')"
                    :readonly="readonly ?? false"
                    :required="!readonly"
                    :rules="[(val) => val != null || $t('validation.maxRuntimeRequired')]"
                />
            </div>

            <div v-if="!readonly" class="col-12 flex items-center q-mt-sm">
                <q-toggle
                    v-model="gpuEnabled"
                    :label="$t('action.enableGpu')"
                />
            </div>

            <div v-if="readonly" class="col-6">
                <AppInput
                    :model-value="hasGpu ? $t('common.enabled') : $t('common.disabled')"
                    :label="$t('action.gpuAcceleration')"
                    readonly
                />
            </div>

            <div v-if="hasGpu || (!readonly && gpuEnabled)" class="col-6">
                <AppInput
                    v-model.number="model.gpuMemory"
                    :label="$t('action.gpuMemoryGb')"
                    type="number"
                    :readonly="readonly ?? false"
                    :rules="[(val) => val > 0 || $t('validation.gpuMemoryPositive')]"
                />
            </div>
        </div>
    </div>
</template>

<script setup lang="ts">
import AppInput from 'components/common/app-input.vue';
import { computed, ref, watch } from 'vue';

const props = defineProps<{
    readonly?: boolean;
}>();

const model = defineModel<{
    cpuCores: number;
    cpuMemory: number;
    maxRuntime: number;
    gpuMemory: number;
}>({ required: true });

// eslint-disable-next-line @typescript-eslint/no-unnecessary-condition
const hasGpu = computed(() => (model.value.gpuMemory ?? -1) > -1);
const gpuEnabled = ref(hasGpu.value);

// Sync toggle changes to model
watch(gpuEnabled, (enabled) => {
    if (!props.readonly) {
        if (!enabled) model.value.gpuMemory = -1;
        else if (model.value.gpuMemory === -1) model.value.gpuMemory = 6;
    }
});
</script>

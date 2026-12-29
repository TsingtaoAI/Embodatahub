<template>
    <section class="kinematics">
        <label
            >{{ copy.kinematics.importUrdf }}
            <input type="file" accept=".urdf" @change="upload"
        /></label>
        <label
            >{{ copy.kinematics.endEffectorLink }}
            <Input v-model:value="endEffectorLink"
        /></label>
        <label
            >{{ copy.kinematics.jointNames }} <Input v-model:value="jointNames"
        /></label>
        <label
            >{{ copy.kinematics.jointStateIndices }}
            <Input v-model:value="jointStateIndices"
        /></label>
        <label
            >{{ copy.kinematics.eefPositionIndices }}
            <Input v-model:value="eefPositionIndices"
        /></label>
        <label
            >{{ copy.kinematics.tolerance }}
            <input v-model.number="tolerance" type="number" step="0.01"
        /></label>
        <label
            ><input v-model="resolveTcpOffset" type="checkbox" />
            {{ copy.kinematics.tcpOffset }}</label
        >
        <Button :loading="saving" @click="save">{{
            copy.kinematics.saveConfig
        }}</Button>
    </section>
</template>

<script setup lang="ts">
import { Button, Input } from 'antdv-next';
import { ref, watch } from 'vue';
import type { FilterConfig, FilterDetail } from '../../api';
import type { Translation } from '../../i18n';

const props = defineProps<{
    copy: Translation;
    detail: FilterDetail;
    saving: boolean;
}>();
const emit = defineEmits<{
    upload: [file: File];
    save: [config: Partial<FilterConfig>];
}>();
const endEffectorLink = ref('');
const jointNames = ref('');
const jointStateIndices = ref('');
const eefPositionIndices = ref('');
const tolerance = ref(0.05);
const resolveTcpOffset = ref(true);

watch(
    () => props.detail.parameters,
    (parameters) => {
        endEffectorLink.value = String(parameters.end_effector_link ?? '');
        jointNames.value =
            (parameters.joint_names as string[] | undefined)?.join(', ') ?? '';
        jointStateIndices.value =
            (parameters.joint_state_indices as number[] | undefined)?.join(
                ', ',
            ) ?? '';
        eefPositionIndices.value =
            (parameters.eef_position_indices as number[] | undefined)?.join(
                ', ',
            ) ?? '';
        tolerance.value = Number(parameters.position_tolerance ?? 0.05);
        resolveTcpOffset.value = Boolean(parameters.resolve_tcp_offset ?? true);
    },
    { immediate: true },
);

function numberList(value: string) {
    return value
        .split(',')
        .map((item) => item.trim())
        .filter(Boolean)
        .map(Number)
        .filter(Number.isFinite);
}

function save() {
    emit('save', {
        kinematics: {
            urdf_path:
                (props.detail.parameters.urdf_path as
                    | string
                    | null
                    | undefined) ?? null,
            end_effector_link: endEffectorLink.value.trim() || null,
            joint_names: jointNames.value
                .split(',')
                .map((item) => item.trim())
                .filter(Boolean),
            joint_state_indices: numberList(jointStateIndices.value),
            eef_position_indices: numberList(eefPositionIndices.value),
            position_tolerance: Number(tolerance.value) || 0.05,
            resolve_tcp_offset: resolveTcpOffset.value,
        },
    });
}

function upload(event: Event) {
    const file = (event.target as HTMLInputElement).files?.[0];
    if (file) emit('upload', file);
}
</script>

<style scoped>
.kinematics {
    display: flex;
    flex-wrap: wrap;
    gap: 12px;
    align-items: end;
}
label {
    display: grid;
    gap: 6px;
}
</style>

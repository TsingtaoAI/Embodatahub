<template>
    <section>
        <strong>{{
            copy.filterDetail.metadataSummary(summary.passed, summary.total)
        }}</strong>
        <p>
            {{
                detail.findings.length > 0
                    ? copy.quality.issuesFound(detail.findings.length)
                    : copy.filterDetail.metadataAllPassed
            }}
        </p>
        <table>
            <thead>
                <tr>
                    <th>{{ copy.filterDetail.metadataCheck }}</th>
                    <th>{{ copy.filterDetail.metadataScope }}</th>
                    <th>{{ copy.filterDetail.metadataExpected }}</th>
                    <th>{{ copy.filterDetail.metadataActual }}</th>
                    <th>{{ copy.status.passed }}</th>
                </tr>
            </thead>
            <tbody>
                <tr v-for="(row, index) in rows" :key="index">
                    <td>{{ checkLabel(row) }}</td>
                    <td>
                        {{
                            row.scope === 'dataset'
                                ? copy.filterDetail.metadataScopeDataset
                                : copy.filterDetail.metadataScopeEpisode
                        }}
                    </td>
                    <td>{{ row.expected ?? '—' }}</td>
                    <td>
                        {{ row.value ?? '—' }}
                        <small v-if="row.detail"
                            >{{ copy.filterDetail.metadataDetail }}:
                            {{ row.detail }}</small
                        >
                    </td>
                    <td>{{ status(row.status) }}</td>
                </tr>
            </tbody>
        </table>
    </section>
</template>

<script setup lang="ts">
import { computed } from 'vue';
import type { FilterDetail } from '../../api';
import type { Translation } from '../../i18n';

const props = defineProps<{ copy: Translation; detail: FilterDetail }>();
const rows = computed(() =>
    props.detail.table_rows.filter((row) => row.kind === 'inspection'),
);
const summary = computed(() => {
    const parameters = props.detail.parameters.summary;
    const record =
        parameters && typeof parameters === 'object'
            ? (parameters as Record<string, unknown>)
            : {};
    return {
        passed:
            typeof record.passed === 'number'
                ? record.passed
                : rows.value.filter((row) => row.status === 'passed').length,
        total:
            typeof record.total_checks === 'number'
                ? record.total_checks
                : rows.value.length,
    };
});
function status(value: unknown) {
    if (value === 'warning')
        return props.copy.filterDetail.metadataStatusWarning;
    if (value === 'info') return props.copy.filterDetail.metadataStatusInfo;
    return props.copy.filterDetail.metadataStatusPassed;
}
function checkLabel(row: Record<string, unknown>) {
    const code = String(row.check ?? '');
    return (
        props.copy.filterDetail.metadataChecks[code] ??
        String(row.label ?? code)
    );
}
</script>

<style scoped>
table {
    width: 100%;
    border-collapse: collapse;
}
th,
td {
    padding: 8px;
    text-align: left;
    border-bottom: 1px solid #eee;
}
small {
    display: block;
}
</style>

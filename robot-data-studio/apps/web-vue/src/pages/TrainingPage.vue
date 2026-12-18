<template>
  <section class="training-page">
    <header>
      <div>
        <h2>{{ copy.training.title }}</h2>
        <p>{{ copy.training.description }}</p>
      </div>
      <Button @click="training.refresh">{{ copy.training.refresh }}</Button>
    </header>
    <Alert v-if="actionError" type="error" :title="actionError.message" />
    <section class="panel">
      <h3>{{ copy.training.gpuTitle }}</h3>
      <Alert v-if="training.gpus.error.value" type="error" :title="copy.training.gpuUnavailable" />
      <p v-if="training.gpus.data.value?.length === 0">{{ copy.training.gpuEmpty }}</p>
      <Table
        :columns="gpuColumns"
        :data-source="training.gpus.data.value ?? []"
        :pagination="false"
        row-key="index"
        size="small"
      >
        <template #bodyCell="{ column, record }">
          <template v-if="column.key === 'gpu'">
            <strong>GPU{{ record.index }}</strong> · {{ record.name }}
          </template>
          <template v-else-if="column.key === 'memory'">
            {{ record.memory_free_mb }} / {{ record.memory_total_mb }} MiB
          </template>
          <template v-else-if="column.key === 'state'">
            {{ record.eligible ? copy.training.gpuEligible : copy.training.gpuBlocked }}
            <p v-if="record.reason">{{ record.reason }}</p>
          </template>
          <template v-else-if="column.key === 'processes'">
            {{ record.processes.length > 0 ? record.processes.join(', ') : copy.training.gpuProcessNone }}
          </template>
        </template>
      </Table>
    </section>
    <section class="panel">
      <h3>{{ copy.training.jobsTitle }}</h3>
      <div class="form-row">
        <label>{{ copy.training.configLabel }}
          <Select v-model:value="training.configId.value" :options="configOptions" />
        </label>
        <label
          >{{ copy.training.runName }}
          <Input v-model:value="training.runName.value" :title="copy.training.runNameHint" />
        </label>
        <label
          >{{ copy.training.gpuCount }}
          <InputNumber v-model:value="training.gpuCount.value" :min="1" :max="4" />
        </label>
        <label
          >{{ copy.training.maxSteps }}
          <InputNumber v-model:value="training.maxSteps.value" :min="1" />
        </label>
        <Button
          type="primary"
          :disabled="!selectedConfig || !training.runName.value.trim()"
          :loading="training.create.isPending.value"
          @click="training.create.mutate()"
        >
          {{ copy.training.submit }}
        </Button>
      </div>
      <p v-if="training.jobs.data.value?.length === 0">{{ copy.training.jobsEmpty }}</p>
      <Table
        v-if="training.jobs.data.value?.length"
        :columns="jobColumns"
        :data-source="training.jobs.data.value"
        :pagination="false"
        row-key="id"
        size="small"
      >
        <template #bodyCell="{ column, record }">
          <template v-if="column.key === 'run'">
            {{ record.spec.run_name }}<br /><small>{{ record.spec.config_id }}</small>
          </template>
          <template v-else-if="column.key === 'state'">
            {{ copy.training.state[record.state] }}
            <p v-if="record.error">{{ record.error }}</p>
          </template>
          <template v-else-if="column.key === 'gpus'">{{ record.spec.gpu_indexes.join(', ') }}</template>
          <template v-else-if="column.key === 'step'">
            {{ record.last_step ?? '—' }} / {{ record.spec.max_steps }}
          </template>
          <template v-else-if="column.key === 'created'">
            {{ new Date(record.created_at).toLocaleString() }}
          </template>
          <template v-else-if="column.key === 'actions'">
            <Button
              type="link"
              @click="() => training.logJobId.value = training.logJobId.value === record.id ? null : record.id"
              >{{ training.logJobId.value === record.id ? copy.training.logsHide : copy.training.logsShow }}</Button
            >
            <Button
              type="link"
              :disabled="!activeStates.includes(record.state)"
              :loading="training.stop.isPending.value && training.stop.variables.value === record.id"
              @click="() => training.stop.mutate(record.id)"
              >{{ copy.training.stop }}</Button
            >
            <Button
              type="link"
              :disabled="activeStates.includes(record.state)"
              :loading="training.remove.isPending.value && training.remove.variables.value === record.id"
              @click="() => training.remove.mutate(record.id)"
              >{{ copy.training.remove }}</Button
            >
          </template>
        </template>
      </Table>
      <TrainingLog v-if="training.logJobId.value" :job-id="training.logJobId.value" :copy="copy" />
    </section>
  </section>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { Alert, Button, Input, InputNumber, Select, Table } from 'antdv-next'
import type { TrainingState } from '../api'
import TrainingLog from '../components/training/TrainingLog.vue'
import { useTraining } from '../composables/useTraining'
import type { Translation } from '../i18n'

const props = defineProps<{ copy: Translation; projectId: string | null }>()
const training = useTraining(computed(() => props.projectId))
const activeStates: TrainingState[] = ['pending', 'launching', 'running']
const selectedConfig = computed(
  () => training.configId.value || training.configs.data.value?.[0]?.config_id || '',
)
const actionError = computed(
  () => training.create.error.value ?? training.stop.error.value ?? training.remove.error.value,
)
const configOptions = computed(() =>
  (training.configs.data.value ?? []).map((config) => ({
    value: config.config_id,
    label: config.config_id,
  })),
)
const gpuColumns = computed(() => [
  { title: props.copy.training.colGpus, key: 'gpu' },
  { title: props.copy.training.gpuFree, key: 'memory' },
  { title: props.copy.training.colState, key: 'state' },
  { title: props.copy.training.colActions, key: 'processes' },
])
const jobColumns = computed(() => [
  { title: props.copy.training.colRun, key: 'run' },
  { title: props.copy.training.colState, key: 'state' },
  { title: props.copy.training.colGpus, key: 'gpus' },
  { title: props.copy.training.colStep, key: 'step' },
  { title: props.copy.training.colCreated, key: 'created' },
  { title: props.copy.training.colActions, key: 'actions' },
])
</script>

<style scoped>
.training-page {
  padding: 24px;
  overflow: auto;
}
header {
  display: flex;
  justify-content: space-between;
  gap: 16px;
}
.panel {
  border: 1px solid #e2e8f0;
  padding: 16px;
  margin-top: 16px;
}
.form-row {
  display: flex;
  flex-wrap: wrap;
  align-items: end;
  gap: 12px;
  margin-bottom: 12px;
}
label {
  display: grid;
  gap: 6px;
}
</style>

<template>
  <section class="alignment-page">
    <h2>{{ copy.alignment.title }}</h2>
    <p>{{ copy.alignment.description }}</p>
    <Tabs :active-key="tab" :items="navigation" @change="changeTab" />
    <Row v-if="tab === 'temporal'" :gutter="24" class="alignment-columns">
      <Col :xs="24" :xl="16">
        <Card class="alignment-card">
          <Space class="alignment-runbar" align="center">
            <Button type="primary" :loading="alignment.isPending.value" @click="run">
              {{ copy.alignment.runAlignment }}
            </Button>
          </Space>
          <Form
            layout="horizontal"
            :label-col="{ span: 8 }"
            :wrapper-col="{ span: 16 }"
          >
            <Row :gutter="[16, 0]">
              <Col :xs="24" :lg="12">
                <FormItem :label="copy.alignment.targetFps">
                  <InputNumber v-model:value="targetFps" :min="1" :max="200" />
                </FormItem>
              </Col>
              <Col :xs="24" :lg="12">
                <FormItem :label="copy.alignment.interpolation">
                  <Select
                    v-model:value="interpolation"
                    :options="[
                      { value: 'nearest', label: 'Nearest' },
                      { value: 'linear', label: 'Linear' },
                      { value: 'cubic', label: 'Cubic' },
                    ]"
                  />
                </FormItem>
              </Col>
              <Col :xs="24" :lg="12">
                <FormItem :label="copy.alignment.maxGapFill">
                  <InputNumber v-model:value="maxGap" :min="0" :max="5000" />
                </FormItem>
              </Col>
              <Col :xs="24" :lg="12">
                <FormItem :label="copy.alignment.jitterThreshold">
                  <InputNumber v-model:value="jitter" :min="0" :max="100" :step="0.5" />
                </FormItem>
              </Col>
              <Col :xs="24">
                <FormItem label="Demo Streams (JSON)" :label-col="{ span: 4 }" :wrapper-col="{ span: 20 }">
                  <TextArea v-model:value="streams" :rows="6" />
                </FormItem>
              </Col>
            </Row>
          </Form>
          <Alert
            v-if="validationError || alignment.error.value"
            type="error"
            show-icon
            :title="validationError || alignment.error.value?.message"
          />
        </Card>
      </Col>
      <Col :xs="24" :xl="8">
        <Card class="alignment-card" :title="copy.alignment.results">
          <template v-if="alignment.data.value">
            <p>{{ copy.alignment.overallScore }}: {{ alignment.data.value.alignment_score?.toFixed(4) ?? '—' }}</p>
            <p>Duration: {{ alignment.data.value.total_duration_s?.toFixed(2) ?? '—' }} s</p>
            <p>Frames: {{ alignment.data.value.aligned_frame_count ?? '—' }}</p>
            <section v-if="alignment.data.value.sensor_stats">
              <h4>Sensor Stats</h4>
              <p v-for="(stats, name) in alignment.data.value.sensor_stats" :key="name">
                {{ name }}: {{ stats.native_fps }} Hz, {{ stats.sample_count }} samples,
                coverage {{ (stats.coverage_ratio * 100).toFixed(1) }}%
              </p>
            </section>
            <section v-if="alignment.data.value.issues?.length">
              <h4>{{ copy.alignment.issues }}</h4>
              <p v-for="(issue, index) in alignment.data.value.issues" :key="index">
                [{{ issue.severity }}] {{ issue.sensor }}: {{ issue.detail }}
              </p>
            </section>
          </template>
          <p v-else>{{ copy.alignment.notRun }}</p>
        </Card>
      </Col>
    </Row>
    <Card v-else-if="tab === 'cross-modal'" class="alignment-card cross-modal-card">
      <Form layout="horizontal" :label-col="{ span: 8 }" :wrapper-col="{ span: 16 }">
        <Row :gutter="[16, 0]">
          <Col :xs="24" :lg="12">
            <FormItem>
              <Checkbox v-model:checked="visionTactile">{{ copy.alignment.enableVisionTactile }}</Checkbox>
            </FormItem>
          </Col>
          <Col :xs="24" :lg="12">
            <FormItem>
              <Checkbox v-model:checked="actionVision">{{ copy.alignment.enableActionVision }}</Checkbox>
            </FormItem>
          </Col>
          <Col :xs="24" :lg="12">
            <FormItem :label="copy.alignment.similarityThreshold">
              <Slider v-model:value="threshold" :min="0" :max="1" :step="0.05" />
              {{ threshold.toFixed(2) }}
            </FormItem>
          </Col>
          <Col :xs="24" :lg="12">
            <FormItem :label="copy.alignment.dtwRadius">
              <InputNumber v-model:value="radius" :min="1" :max="100" />
            </FormItem>
          </Col>
          <Col :xs="24" :lg="12">
            <FormItem :label="copy.alignment.device">
              <Select
                v-model:value="device"
                :options="[
                  { value: 'cpu', label: 'CPU' },
                  { value: 'cuda', label: 'CUDA (GPU)' },
                ]"
              />
            </FormItem>
          </Col>
        </Row>
      </Form>
      <Alert type="info" show-icon :title="copy.alignment.crossModalDesc" />
      <p>Cross-modal alignment runs as part of the Dataset QC pipeline.</p>
    </Card>
    <section v-else>
      <p>{{ copy.alignment.modelsDesc }}</p>
      <Alert
        v-if="models.error.value || modelAction.error.value"
        type="error"
        :title="models.error.value?.message ?? modelAction.error.value?.message"
      />
      <div v-for="(model, id) in models.data.value" :key="id" class="model">
        <div>
          <strong>{{ model.display_name }}</strong> ·
          {{ model.required ? copy.alignment.required : copy.alignment.optional }} ·
          {{ model.cached ? copy.alignment.cached : copy.alignment.notCached }}
          <p>{{ model.description }} · {{ model.file_size_mb }} MB</p>
        </div>
        <Button
          :loading="modelAction.isPending.value"
          @click="() =>
            modelAction.mutate({ id: String(id), action: model.cached ? 'remove' : 'download' })
          "
          >{{ model.cached ? 'Remove' : 'Download' }}</Button
        >
      </div>
    </section>
  </section>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { useMutation, useQuery, useQueryClient } from '@tanstack/vue-query'
import {
  Alert,
  Button,
  Card,
  Checkbox,
  Col,
  Form,
  FormItem,
  InputNumber,
  Row,
  Select,
  Space,
  Slider,
  Tabs,
  TextArea,
} from 'antdv-next'
import { changeAlignmentModel, listAlignmentModels, runTemporalAlignment } from '../api/alignment'
import type { Translation } from '../i18n'

const props = defineProps<{ copy: Translation }>()
const tab = ref<'temporal' | 'cross-modal' | 'models'>('temporal')
const targetFps = ref(30)
const interpolation = ref('linear')
const maxGap = ref(100)
const jitter = ref(5)
const visionTactile = ref(true)
const actionVision = ref(true)
const threshold = ref(0.6)
const radius = ref(10)
const device = ref('cpu')
const streams = ref(
  JSON.stringify(
    [
      {
        name: 'robot_joints',
        timestamps: Array.from({ length: 100 }, (_, index) => index / 200),
        modality: 'joint',
      },
      {
        name: 'camera_rgb',
        timestamps: Array.from({ length: 30 }, (_, index) => index / 30),
        modality: 'vision',
      },
      {
        name: 'tactile_gelsight',
        timestamps: Array.from({ length: 60 }, (_, index) => index / 500 + 0.002),
        modality: 'tactile',
      },
    ],
    null,
    2,
  ),
)
const validationError = ref<string | null>(null)
const client = useQueryClient()
const models = useQuery({
  queryKey: ['alignment-models'],
  queryFn: listAlignmentModels,
  enabled: () => tab.value === 'models',
})
const modelAction = useMutation({
  mutationFn: ({ id, action }: { id: string; action: 'download' | 'remove' }) =>
    changeAlignmentModel(id, action),
  onSuccess: () => client.invalidateQueries({ queryKey: ['alignment-models'] }),
})
const alignment = useMutation({ mutationFn: runTemporalAlignment })
const navigation = computed(() => [
  { key: 'temporal', label: props.copy.alignment.temporal },
  { key: 'cross-modal', label: props.copy.alignment.crossModal },
  { key: 'models', label: props.copy.alignment.models },
])

function changeTab(value: string) {
  if (value === 'temporal' || value === 'cross-modal' || value === 'models') tab.value = value
}

function run() {
  validationError.value = null
  try {
    const parsed = JSON.parse(streams.value)
    alignment.mutate({
      streams: parsed,
      config: {
        target_fps: targetFps.value,
        interpolation: interpolation.value,
        max_gap_fill_ms: maxGap.value,
        timestamp_jitter_threshold_ms: jitter.value,
      },
    })
  } catch {
    validationError.value = 'JSON 格式无效，请检查传感器数据'
  }
}
</script>

<style scoped>
.alignment-page {
  padding: 24px;
}

.alignment-columns {
  align-items: flex-start;
}

.alignment-card {
  height: 100%;
}

.alignment-runbar {
  display: flex;
  justify-content: space-between;
  width: 100%;
  margin-bottom: 20px;
}

.alignment-card :deep(.ant-input-number),
.alignment-card :deep(.ant-select) {
  width: 100%;
}

.cross-modal-card {
  max-width: 1200px;
}

pre {
  white-space: pre-wrap;
  overflow: auto;
}
.model {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  padding: 12px;
  border: 1px solid #eee;
}
</style>

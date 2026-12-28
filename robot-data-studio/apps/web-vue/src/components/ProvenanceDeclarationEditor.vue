<template>
  <div class="provenance-editor">
    <template v-if="origin === 'real'">
      <section class="editor-section">
        <div class="editor-heading">
          <h4>{{ copy.import.signalsSection }}</h4>
          <Space size="small">
            <Button size="small" @click="fillCommonSignals">{{
              copy.import.fillCommonSignals
            }}</Button>
            <Button size="small" type="primary" @click="addSignal">{{
              copy.import.addSignal
            }}</Button>
          </Space>
        </div>
        <p class="editor-help">{{ copy.import.signalsSectionHelp }}</p>
        <div
          v-for="(row, index) in signalRows"
          :key="index"
          class="editor-row signal-row"
        >
          <Input
            v-model:value="row.signal"
            :aria-label="`${copy.import.signalPath} ${index + 1}`"
            :placeholder="copy.import.signalPathPlaceholder"
          />
          <Select
            v-model:value="row.derivation"
            :options="realDerivationOptions"
            :aria-label="`${copy.import.signalDerivation} ${index + 1}`"
          />
          <Button
            size="small"
            danger
            :aria-label="`${copy.import.remove} ${index + 1}`"
            @click="signalRows.splice(index, 1)"
            >{{ copy.import.remove }}</Button
          >
        </div>
        <p v-if="signalRows.length === 0" class="editor-empty">
          {{ copy.import.noSignalsYet }}
        </p>
        <div class="doc-toggle">
          <Button type="link" size="small" @click="showDocEditor = !showDocEditor">{{
            showDocEditor ? copy.import.hideProvenanceDoc : copy.import.useProvenanceDocOptional
          }}</Button>
        </div>
      </section>
    </template>
    <section v-if="docEditorVisible" class="editor-section">
      <h4>{{ copy.import.provenanceDocSection }}</h4>
      <p class="editor-help">
        {{
          origin === 'real'
            ? copy.import.provenanceDocHelpReal
            : copy.import.provenanceDocHelpSynthetic
        }}
      </p>
      <template v-if="isSyntheticOrigin">
        <div class="editor-heading">
          <h5>{{ copy.import.generatorsSection }}</h5>
          <Button size="small" type="primary" @click="addGenerator">{{
            copy.import.addGenerator
          }}</Button>
        </div>
        <p class="editor-help">{{ copy.import.generatorsHelp }}</p>
        <div
          v-for="(row, index) in generatorRows"
          :key="index"
          class="editor-row generator-row"
        >
          <Input
            v-model:value="row.name"
            :aria-label="`${copy.import.generatorFieldName} ${index + 1}`"
            :placeholder="copy.import.generatorFieldNamePlaceholder"
          />
          <Input
            v-model:value="row.version"
            :aria-label="`${copy.import.generatorFieldVersion} ${index + 1}`"
            :placeholder="copy.import.generatorFieldVersionPlaceholder"
          />
          <Input
            v-model:value="row.assetRefs"
            :aria-label="`${copy.import.generatorFieldRefs} ${index + 1}`"
            :placeholder="copy.import.generatorFieldRefsPlaceholder"
          />
          <Button
            size="small"
            danger
            :aria-label="`${copy.import.remove} ${copy.import.generatorFieldName} ${index + 1}`"
            @click="generatorRows.splice(index, 1)"
            >{{ copy.import.remove }}</Button
          >
        </div>
      </template>
      <div v-if="docSignalsVisible" class="doc-signals">
        <div class="editor-heading">
          <h5>{{ copy.import.docSignalsSection }}</h5>
          <Button size="small" @click="addDocSignal">{{ copy.import.addDocSignal }}</Button>
        </div>
        <p class="editor-help">{{ copy.import.docSignalsHelp }}</p>
        <div
          v-for="(row, index) in docSignalRows"
          :key="index"
          class="doc-signal-row"
        >
          <div class="editor-row signal-row">
            <Input
              v-model:value="row.signal"
              :aria-label="`${copy.import.docSignalPath} ${index + 1}`"
              :placeholder="copy.import.signalPathPlaceholder"
            />
            <Select
              v-model:value="row.derivation"
              :options="derivationOptions"
              :aria-label="`${copy.import.docSignalDerivation} ${index + 1}`"
            />
            <Button
              size="small"
              danger
              :aria-label="`${copy.import.remove} ${copy.import.docSignalPath} ${index + 1}`"
              @click="docSignalRows.splice(index, 1)"
              >{{ copy.import.remove }}</Button
            >
          </div>
          <div v-if="row.derivation === 'distilled'" class="distilled-fields">
            <Input
              v-model:value="row.producerName"
              :aria-label="`${copy.import.distilledProducerName} ${index + 1}`"
              :placeholder="copy.import.distilledProducerName"
            />
            <Input
              v-model:value="row.producerVersion"
              :aria-label="`${copy.import.distilledProducerVersion} ${index + 1}`"
              :placeholder="copy.import.distilledProducerVersion"
            />
            <Input
              v-model:value="row.teacherDatasetRefs"
              :aria-label="`${copy.import.distilledTeacherRefs} ${index + 1}`"
              :placeholder="copy.import.distilledTeacherRefs"
            />
            <Input
              v-model:value="row.calibrationRefs"
              :aria-label="`${copy.import.distilledCalibrationRefs} ${index + 1}`"
              :placeholder="copy.import.distilledCalibrationRefs"
            />
            <Select
              v-model:value="row.humanReviewStatus"
              :options="reviewStatusOptions"
              :aria-label="`${copy.import.humanReviewStatus} ${index + 1}`"
            />
          </div>
        </div>
      </div>
      <div v-else class="doc-toggle">
        <Button type="link" size="small" @click="showDocSignals = true">{{
          copy.import.docSignalsToggle
        }}</Button>
      </div>
    </section>
    <Alert
      v-if="signalsRequired"
      type="warning"
      show-icon
      :message="copy.import.signalsRequiredHint"
    />
    <Alert
      v-if="generatorsRequired"
      type="warning"
      show-icon
      :message="copy.import.generatorsRequiredHint"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Alert, Button, Input, Select, Space } from 'antdv-next'
import type { Translation } from '../i18n'

type UploadOrigin = 'real' | 'synthetic' | 'mixed'
type Derivation = 'recorded' | 'estimated' | 'distilled' | 'absent'
type ReviewStatus = 'pending' | 'approved' | 'rejected' | 'not_reviewed'

interface SignalRow {
  signal: string
  derivation: Derivation
}

interface GeneratorRow {
  name: string
  version: string
  assetRefs: string
}

interface DocSignalRow {
  signal: string
  derivation: Derivation
  producerName: string
  producerVersion: string
  teacherDatasetRefs: string
  calibrationRefs: string
  humanReviewStatus: ReviewStatus
}

interface GeneratorPayload {
  name: string
  version: string
  asset_refs: string[]
}

interface DocSignalPayload {
  signal: string
  derivation: Derivation
  producer?: { name: string; version: string }
  teacher_dataset_refs?: string[]
  calibration_refs?: string[]
  human_review_status?: ReviewStatus
}

const props = defineProps<{ origin: UploadOrigin | undefined; copy: Translation }>()
const emit = defineEmits<{ provenance: [value: string]; signals: [value: string] }>()

const showDocEditor = ref(false)
const showDocSignals = ref(false)
const signalRows = ref<SignalRow[]>([])
const generatorRows = ref<GeneratorRow[]>([])
const docSignalRows = ref<DocSignalRow[]>([])

const derivationOptions = computed(() => [
  { label: props.copy.import.derivationRecorded, value: 'recorded' },
  { label: props.copy.import.derivationEstimated, value: 'estimated' },
  { label: props.copy.import.derivationDistilled, value: 'distilled' },
  { label: props.copy.import.derivationAbsent, value: 'absent' },
])
const realDerivationOptions = computed(() =>
  derivationOptions.value.filter((option) => option.value === 'recorded'),
)
const reviewStatusOptions = computed(() => [
  { label: props.copy.import.reviewPending, value: 'pending' },
  { label: props.copy.import.reviewApproved, value: 'approved' },
  { label: props.copy.import.reviewRejected, value: 'rejected' },
  { label: props.copy.import.reviewNotReviewed, value: 'not_reviewed' },
])

const isSyntheticOrigin = computed(
  () => props.origin === 'synthetic' || props.origin === 'mixed',
)
const docEditorVisible = computed(() => isSyntheticOrigin.value || showDocEditor.value)
const docSignalsVisible = computed(
  () => showDocSignals.value || docSignalRows.value.length > 0,
)
const generatorPayloads = computed<GeneratorPayload[]>(() => {
  if (!isSyntheticOrigin.value) return []
  return generatorRows.value
    .map((row) => ({
      name: row.name.trim(),
      version: row.version.trim(),
      asset_refs: splitRefs(row.assetRefs),
    }))
    .filter((row) => row.name || row.version || row.asset_refs.length > 0)
})
const docSignalPayloads = computed<DocSignalPayload[]>(() =>
  docSignalRows.value
    .filter((row) => row.signal.trim())
    .map((row) => {
      const payload: DocSignalPayload = {
        signal: row.signal.trim(),
        derivation: row.derivation,
      }
      if (row.derivation === 'distilled') {
        payload.producer = {
          name: row.producerName.trim(),
          version: row.producerVersion.trim(),
        }
        payload.teacher_dataset_refs = splitRefs(row.teacherDatasetRefs)
        payload.calibration_refs = splitRefs(row.calibrationRefs)
        payload.human_review_status = row.humanReviewStatus
      }
      return payload
    }),
)

const provenanceJson = computed(() => {
  const origin = props.origin
  if (!origin) return ''
  if (origin === 'real' && !showDocEditor.value) return ''
  const generators = generatorPayloads.value
  const signals = docSignalPayloads.value
  if (origin === 'real' && signals.length === 0) return ''
  const document: Record<string, unknown> = {
    schema_version: '1.0',
    asset_type: 'dataset',
    asset_id: '',
    source: origin,
    signals,
  }
  if (generators.length > 0) document.generators = generators
  return JSON.stringify(document)
})

const signalsJson = computed(() => {
  if (props.origin !== 'real') return ''
  const declarations: Record<string, string> = {}
  for (const row of signalRows.value) {
    const signal = row.signal.trim()
    if (signal) declarations[signal] = row.derivation
  }
  return Object.keys(declarations).length > 0 ? JSON.stringify(declarations) : ''
})

const signalsRequired = computed(
  () => props.origin === 'real' && !signalsJson.value && !provenanceJson.value,
)
const generatorsRequired = computed(() => {
  if (!isSyntheticOrigin.value) return false
  const rows = generatorPayloads.value
  return (
    rows.length === 0 ||
    rows.some((row) => !row.name || !row.version || row.asset_refs.length === 0)
  )
})

watch(provenanceJson, (value) => emit('provenance', value), { immediate: true })
watch(signalsJson, (value) => emit('signals', value), { immediate: true })
watch(
  () => props.origin,
  (origin) => {
    if (origin === 'real' && signalRows.value.length === 0) {
      fillCommonSignals()
    }
    if ((origin === 'synthetic' || origin === 'mixed') && generatorRows.value.length === 0) {
      addGenerator()
    }
  },
  { immediate: true },
)

function splitRefs(value: string) {
  return value
    .split(',')
    .map((item) => item.trim())
    .filter(Boolean)
}

function addSignal() {
  signalRows.value.push({ signal: '', derivation: 'recorded' })
}

function fillCommonSignals() {
  const existing = new Set(signalRows.value.map((row) => row.signal.trim()))
  for (const signal of ['observation.state', 'action']) {
    if (!existing.has(signal)) {
      signalRows.value.push({ signal, derivation: 'recorded' })
    }
  }
}

function addGenerator() {
  generatorRows.value.push({ name: '', version: '', assetRefs: '' })
}

function addDocSignal() {
  docSignalRows.value.push({
    signal: '',
    derivation: 'recorded',
    producerName: '',
    producerVersion: '',
    teacherDatasetRefs: '',
    calibrationRefs: '',
    humanReviewStatus: 'pending',
  })
}
</script>

<style scoped>
.provenance-editor {
  display: grid;
  gap: 16px;
  width: 100%;
}
.editor-section {
  display: grid;
  gap: 8px;
  padding: 12px;
  border: 1px solid #e9ecef;
  border-radius: 8px;
  background: #ffffff;
}
.editor-section h4,
.editor-section h5 {
  margin: 0;
  color: #495057;
}
.editor-section h4 {
  font-size: 14px;
}
.editor-section h5 {
  font-size: 13px;
}
.editor-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.editor-help,
.editor-empty {
  margin: 0;
  color: #868e96;
  font-size: 12px;
}
.editor-row {
  display: grid;
  gap: 8px;
  align-items: center;
}
.signal-row {
  grid-template-columns: minmax(0, 1fr) 200px auto;
}
.generator-row {
  grid-template-columns: minmax(0, 1fr) 150px minmax(0, 1.4fr) auto;
}
.doc-signals {
  display: grid;
  gap: 8px;
  margin-top: 4px;
  padding-top: 8px;
  border-top: 1px solid #f1f3f5;
}
.doc-signal-row {
  display: grid;
  gap: 8px;
  padding: 8px;
  border: 1px dashed #dee2e6;
  border-radius: 8px;
}
.distilled-fields {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}
.doc-toggle {
  justify-self: start;
  padding: 0;
}
@media (max-width: 900px) {
  .signal-row,
  .generator-row,
  .distilled-fields {
    grid-template-columns: 1fr;
  }
}
</style>

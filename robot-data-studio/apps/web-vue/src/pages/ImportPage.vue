<template>
  <section class="import-page">
    <p v-if="projectUuid">{{ copy.import.linkedProject }}: {{ projectName || projectUuid }}</p>
    <Card class="import-provenance" :title="copy.import.sourceProvenanceTitle">
      <Space direction="vertical" size="small" style="width: 100%">
        <Alert
          type="info"
          show-icon
          :message="copy.import.sourceProvenanceHelp"
          :description="copy.import.sourceProvenanceContract"
        />
        <Form layout="vertical">
          <FormItem :label="copy.import.sourceLabel">
            <Select
              v-model:value="uploadOrigin"
              :options="originOptions"
              :placeholder="copy.import.sourcePlaceholder"
            />
          </FormItem>
        </Form>
        <p v-if="uploadOrigin" class="source-description">{{ sourceHelp }}</p>
        <ProvenanceDeclarationEditor
          v-if="uploadOrigin"
          :origin="uploadOrigin"
          :copy="copy"
          @provenance="provenanceJson = $event"
          @signals="signalsJson = $event"
        />
        <p v-else class="declaration-placeholder">{{ copy.import.declarationPlaceholder }}</p>
      </Space>
    </Card>
    <div
      class="upload-zone"
      :class="{ dragging: isDragging }"
      @dragover.prevent="isDragging = true"
      @dragleave.prevent="isDragging = false"
      @drop.prevent="dropFiles"
    >
      <input
        ref="fileInput"
        type="file"
        accept=".zip,.tar.gz,.tgz,.hdf5,.h5,.zarr.zip,.mcap"
        hidden
        @change="chooseFiles($event, false)"
      />
      <input
        ref="folderInput"
        type="file"
        webkitdirectory
        directory
        multiple
        hidden
        @change="chooseFiles($event, true)"
      />
      <p class="upload-title">{{ copy.import.uploadTitle }}</p>
      <p v-if="upload.uploading.value">{{ copy.import.uploading }}</p>
      <p v-else-if="upload.progress.value === 100 && !upload.error.value">{{ copy.import.uploadSuccess }}</p>
      <p v-else-if="!uploadOrigin" class="upload-required">{{ copy.import.chooseSourceBeforeUpload }}</p>
      <p v-else>{{ copy.import.uploadHint }}</p>
      <p v-if="upload.fileName.value">{{ upload.fileName.value }}</p>
      <Progress
        v-if="upload.uploading.value || upload.progress.value"
        :percent="upload.progress.value"
      />
      <Alert v-if="upload.error.value" type="error" :title="upload.error.value" />
      <Button
        :disabled="upload.uploading.value || !uploadOrigin"
        :title="uploadOrigin ? undefined : copy.import.chooseSourceBeforeUpload"
        @click="fileInput?.click()"
        >选择文件</Button
      >
      <Button
        :disabled="upload.uploading.value || !uploadOrigin"
        :title="uploadOrigin ? undefined : copy.import.chooseSourceBeforeUpload"
        @click="folderInput?.click()"
        >选择文件夹</Button
      >
    </div>
    <div class="import-step">
      <h3 class="section-title">{{ copy.import.importSectionTitle }}</h3>
      <p class="section-help">{{ copy.import.importSectionHelp }}</p>
      <div v-if="selectedDatasetName" class="selected-dataset">
        <span class="selected-dataset-label">{{ copy.import.selectedDataset }}</span>
        <strong>{{ selectedDatasetName }}</strong>
        <code class="selected-dataset-path">{{ path }}</code>
        <span v-if="isFromUpload" class="selected-dataset-tag">{{
          copy.import.selectedFromUpload
        }}</span>
      </div>
      <div class="import-form">
        <label>
          <span>{{ copy.import.availableDatasets }}</span>
          <select
            :value="paths.data.value?.includes(path) ? path : ''"
            @change="path = ($event.target as HTMLSelectElement).value"
          >
            <option value="" disabled>{{ copy.import.chooseDataset }}</option>
            <option v-for="item in paths.data.value ?? []" :key="item" :value="item">
              {{ item.split('/').filter(Boolean).pop() }}
            </option>
          </select>
        </label>
        <PathPicker v-model="path" :copy="copy" :label="copy.import.datasetPath" />
        <label>
          <span>{{ copy.import.importFormat }}</span>
          <select v-model="format">
            <option value="auto">{{ copy.import.autoDetect }}</option>
            <option v-for="item in importFormats" :key="item.id" :value="item.id">
              {{ item.label }}
            </option>
          </select>
        </label>
        <Button
          type="primary"
          :disabled="!path.trim() || cleaning"
          :loading="importMutation.isPending.value"
          @click="importMutation.mutate()"
        >
          {{ copy.import.importDataset }}
        </Button>
      </div>
      <p class="field-help">{{ copy.import.importFormatHelp }}</p>
      <p class="action-hint">{{ copy.import.importActionHint }}</p>
      <Alert
        v-if="importMutation.error.value"
        type="error"
        :title="importMutation.error.value.message"
      />
      <div class="metadata-toggle">
        <Button type="link" size="small" @click="showMetadata = !showMetadata">
          {{ showMetadata ? copy.import.hideMetadata : copy.import.showMetadata }}
        </Button>
      </div>
      <div v-if="showMetadata" class="metadata-panel">
        <p class="field-help">{{ copy.import.metadataHelp }}</p>
        <div class="import-form import-metadata">
          <label>
            <span>{{ copy.import.scene }}</span>
            <Input v-model:value="scene" :placeholder="copy.import.scenePlaceholder" />
          </label>
          <label>
            <span>{{ copy.import.taskVersion }}</span>
            <Input v-model:value="taskVersion" :placeholder="copy.import.taskVersionPlaceholder" />
          </label>
          <label>
            <span>{{ copy.import.generatorVersion }}</span>
            <Input
              v-model:value="generatorVersion"
              :placeholder="copy.import.generatorVersionPlaceholder"
            />
          </label>
        </div>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useMutation, useQuery } from '@tanstack/vue-query'
import { Alert, Button, Card, Form, FormItem, Input, Progress, Select, Space } from 'antdv-next'
import { importDataset, listDatasetPaths, listFormats, type Project } from '../api'
import PathPicker from '../components/PathPicker.vue'
import ProvenanceDeclarationEditor from '../components/ProvenanceDeclarationEditor.vue'
import { useDatasetUpload } from '../composables/useDatasetUpload'
import type { Translation } from '../i18n'

const props = defineProps<{
  copy: Translation
  initialPath: string
  projectUuid: string | null
  projectName: string
  cleaning?: boolean
}>()
const emit = defineEmits<{ imported: [project: Project] }>()
const path = ref(props.initialPath)
const format = ref('auto')
const scene = ref('')
const taskVersion = ref('')
const generatorVersion = ref('')
const showMetadata = ref(false)
const uploadOrigin = ref<'real' | 'synthetic' | 'mixed' | undefined>()
const provenanceJson = ref('')
const signalsJson = ref('')
const originOptions = computed(() => [
  { label: props.copy.import.sourceReal, value: 'real' },
  { label: props.copy.import.sourceSynthetic, value: 'synthetic' },
  { label: props.copy.import.sourceMixed, value: 'mixed' },
])
const sourceHelp = computed(() => {
  if (uploadOrigin.value === 'real') return props.copy.import.sourceRealHelp
  if (uploadOrigin.value === 'synthetic') return props.copy.import.sourceSyntheticHelp
  if (uploadOrigin.value === 'mixed') return props.copy.import.sourceMixedHelp
  return ''
})
const fileInput = ref<HTMLInputElement | null>(null)
const folderInput = ref<HTMLInputElement | null>(null)
const isDragging = ref(false)
const formats = useQuery({ queryKey: ['formats'], queryFn: listFormats })
const paths = useQuery({
  queryKey: ['dataset-paths'],
  queryFn: listDatasetPaths,
  staleTime: 60_000,
})
const importFormats = computed(() => (formats.data.value ?? []).filter((item) => item.can_import))
const upload = useDatasetUpload((uploadedPath) => {
  path.value = uploadedPath
})
const selectedDatasetName = computed(() => path.value.split('/').filter(Boolean).pop() ?? '')
const isFromUpload = computed(
  () => upload.progress.value === 100 && !upload.error.value,
)
watch(uploadOrigin, () => {
  if (upload.error.value === props.copy.import.chooseSourceBeforeUpload) {
    upload.error.value = null
  }
})
const importMutation = useMutation({
  mutationFn: () =>
    importDataset(path.value, format.value, props.projectUuid ?? undefined, {
      scene: scene.value,
      task_version: taskVersion.value,
      generator_version: generatorVersion.value,
    }),
  onSuccess: (project) => { emit('imported', project); },
})

function chooseFiles(event: Event, folder: boolean) {
  const input = event.target as HTMLInputElement
  if (input.files && uploadOrigin.value) {
    void upload.upload(input.files, folder, {
      origin: uploadOrigin.value,
      provenanceJson: provenanceJson.value,
      signalsJson: signalsJson.value,
    })
  }
  input.value = ''
}

function dropFiles(event: DragEvent) {
  isDragging.value = false
  const files = event.dataTransfer?.files
  if (!files?.length) return
  if (!uploadOrigin.value) {
    upload.error.value = props.copy.import.chooseSourceBeforeUpload
    return
  }
  const firstEntry = event.dataTransfer?.items[0]?.webkitGetAsEntry?.()
  void upload.upload(files, Boolean(firstEntry?.isDirectory), {
    origin: uploadOrigin.value,
    provenanceJson: provenanceJson.value,
    signalsJson: signalsJson.value,
  })
}
</script>

<style scoped>
.import-page {
  min-height: 520px;
  padding: 24px;
  border-radius: 10px;
  background: #f8f9fa;
}
.upload-zone {
  min-height: 136px;
  padding: 20px;
  border: 2px dashed #dee2e6;
  border-radius: 10px;
  color: #868e96;
  background: #ffffff;
  text-align: center;
  transition: border-color 0.2s, background 0.2s;
  margin-bottom: 16px;
}
.import-provenance {
  margin-bottom: 16px;
}
.declaration-placeholder {
  margin: 0;
  color: #868e96;
  font-size: 12px;
}
.source-description {
  margin: 0;
  padding: 8px 12px;
  border-radius: 6px;
  color: #495057;
  background: #f8f9fa;
  font-size: 13px;
}
.section-title {
  margin: 20px 0 0;
  color: #495057;
  font-size: 15px;
  font-weight: 600;
}
.import-step {
  margin-top: 4px;
}
.section-help {
  margin: 6px 0 12px;
  color: #868e96;
  font-size: 12px;
}
.selected-dataset {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-bottom: 12px;
  padding: 10px 12px;
  border: 1px solid #d0ebff;
  border-radius: 8px;
  background: #f0f8ff;
}
.selected-dataset-label {
  color: #1976d2;
  font-size: 12px;
  font-weight: 600;
}
.selected-dataset-path {
  color: #868e96;
  font-size: 12px;
  word-break: break-all;
}
.selected-dataset-tag {
  color: #2f9e44;
  font-size: 12px;
}
.field-help {
  margin: 8px 0 0;
  color: #868e96;
  font-size: 12px;
}
.action-hint {
  margin: 6px 0 0;
  color: #495057;
  font-size: 12px;
}
.metadata-toggle {
  margin-top: 12px;
  padding: 0;
}
.metadata-panel {
  margin-top: 8px;
  padding: 12px;
  border: 1px dashed #dee2e6;
  border-radius: 8px;
  background: #ffffff;
}
.upload-title {
  margin: 0 0 6px;
  color: #495057;
  font-size: 14px;
  font-weight: 600;
}
.upload-required {
  color: #d97706;
  font-weight: 600;
}
.upload-zone:hover,
.upload-zone.dragging {
  border-color: #1976d2;
  background: #e3f2fd;
  color: #1976d2;
}
.upload-zone.dragging {
  border-color: #1677ff;
}
.upload-zone button + button {
  margin-left: 8px;
}
.import-form {
  display: grid;
  grid-template-columns: minmax(200px, 0.8fr) minmax(300px, 1.2fr) 190px auto;
  gap: 14px;
  align-items: end;
  padding: 20px 0;
}
.import-page .import-form {
  padding: 0;
}
.import-metadata {
  grid-template-columns: repeat(3, minmax(180px, 1fr));
  margin-top: 8px;
}
.import-form > label {
  display: grid;
  gap: 7px;
  color: #868e96;
  font-size: 11px;
  font-weight: 700;
}
.import-form input,
.import-form select {
  width: 100%;
  min-height: 40px;
  padding: 9px 12px;
  border: 1px solid #dee2e6;
  border-radius: 8px;
  color: #495057;
  background: #ffffff;
}
.import-form :deep(.path-picker) {
  min-width: 0;
}
@media (max-width: 1250px) {
  .import-form {
    grid-template-columns: minmax(200px, 1fr) minmax(300px, 2fr);
  }
}
</style>

<template>
  <section class="import-page">
    <p v-if="projectUuid">{{ copy.import.linkedProject }}: {{ projectName || projectUuid }}</p>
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
        accept=".zip,.tar.gz,.tgz,.hdf5,.h5,.zarr.zip"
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
      <p v-if="upload.uploading.value">{{ copy.import.uploading }}</p>
      <p v-else-if="upload.progress.value === 100 && !upload.error.value">{{ copy.import.uploadSuccess }}</p>
      <p v-else>{{ copy.import.uploadHint }}</p>
      <p v-if="upload.fileName.value">{{ upload.fileName.value }}</p>
      <Progress
        v-if="upload.uploading.value || upload.progress.value"
        :percent="upload.progress.value"
      />
      <Alert v-if="upload.error.value" type="error" :title="upload.error.value" />
      <Button :disabled="upload.uploading.value" @click="fileInput?.click()">选择文件</Button>
      <Button :disabled="upload.uploading.value" @click="folderInput?.click()">选择文件夹</Button>
    </div>
    <div class="import-form">
      <label>
        <span>{{ copy.import.availableDatasets }}</span>
        <select
          :value="paths.data.value?.includes(path) ? path : ''"
          @change="path = ($event.target as HTMLSelectElement).value"
        >
          <option value="">{{ copy.import.chooseDataset }}</option>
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
    <Alert
      v-if="importMutation.error.value"
      type="error"
      :title="importMutation.error.value.message"
    />
  </section>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { useMutation, useQuery } from '@tanstack/vue-query'
import { Alert, Button, Input, Progress } from 'antdv-next'
import { importDataset, listDatasetPaths, listFormats, type Project } from '../api'
import PathPicker from '../components/PathPicker.vue'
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
  if (input.files) void upload.upload(input.files, folder)
  input.value = ''
}

function dropFiles(event: DragEvent) {
  isDragging.value = false
  const files = event.dataTransfer?.files
  if (!files?.length) return
  const firstEntry = event.dataTransfer?.items[0]?.webkitGetAsEntry?.()
  void upload.upload(files, Boolean(firstEntry?.isDirectory))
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
  margin-bottom: 16px;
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

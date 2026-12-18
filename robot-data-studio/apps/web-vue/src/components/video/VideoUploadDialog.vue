<template>
  <Modal
    :open="open"
    :title="copy.video.uploadDialogTitle"
    :width="850"
    centered
    destroy-on-hidden
    :ok-text="copy.video.uploadAndInspect"
    :cancel-text="copy.video.cancel"
    :ok-button-props="{ disabled: !canSubmit }"
    @update:open="emit('update:open', $event)"
    @ok="submit"
    @cancel="emit('update:open', false)"
  >
    <div class="upload-dialog-content">
      <div class="field-label">{{ copy.video.uploadType }}</div>
      <RadioGroup v-model:value="type" :options="options" />
      <div class="field-label">{{ copy.video.defaultArchiveTarget }}</div>
      <div class="default-target-controls">
        <Select
          :value="defaultProject"
          :options="(loadingProjects.data.value?.projects ?? []).map((project) => ({ label: project.name || project.uuid, value: project.uuid }))"
          :loading="loadingProjects.isLoading.value"
          :placeholder="copy.video.chooseProject"
          @change="updateDefaultProject($event || undefined)"
        />
        <Select
          :value="defaultMission"
          :options="(missionsByProject[defaultProject ?? ''] ?? []).map((mission) => ({ label: mission.name || mission.uuid, value: mission.uuid }))"
          :disabled="!defaultProject"
          :placeholder="copy.video.chooseMission"
          @change="defaultMission = $event || undefined"
        />
        <Button
          :disabled="!defaultProject || !defaultMission || files.length === 0"
          @click="applyDefaultToAll"
        >
          {{ copy.video.applyToAll }}
        </Button>
      </div>
      <p class="hint">{{ copy.video.uploadTargetHint }}</p>

      <div class="field-label">{{ type === 'folder' ? copy.video.chooseFolderLabel : copy.video.chooseSingleLabel }}</div>
      <Upload
        :key="type"
        accept="video/*,.mp4,.mov,.mkv,.avi,.webm,.m4v"
        :directory="type === 'folder'"
        :multiple="type === 'folder'"
        :max-count="type === 'single' ? 1 : undefined"
        :file-list="files"
        :show-upload-list="false"
        :before-upload="holdUpload"
        @change="updateFiles"
      >
        <Button>{{ type === 'folder' ? copy.video.chooseFolder : copy.video.chooseVideo }}</Button>
      </Upload>
      <Table
        v-if="files.length > 0"
        class="upload-file-table"
        size="small"
        :columns="fileColumns"
        :data-source="files"
        :row-key="'uid'"
        :pagination="false"
        :scroll="{ y: 300 }"
      >
        <template #bodyCell="{ column, record }">
          <template v-if="column.key === 'project'">
            <Select
              :value="targets[record.uid]?.project_uuid"
              :options="(loadingProjects.data.value?.projects ?? []).map((project) => ({ label: project.name || project.uuid, value: project.uuid }))"
              :placeholder="copy.video.chooseProject"
              @change="updateFileProject(record.uid, $event || undefined)"
            />
          </template>
          <template v-else-if="column.key === 'mission'">
            <Select
              :value="targets[record.uid]?.mission_uuid"
              :options="(missionsByProject[targets[record.uid]?.project_uuid ?? ''] ?? []).map((mission) => ({ label: mission.name || mission.uuid, value: mission.uuid }))"
              :disabled="!targets[record.uid]?.project_uuid"
              :placeholder="copy.video.chooseMission"
              @change="updateFileMission(record.uid, $event || undefined)"
            />
          </template>
          <template v-else-if="column.key === 'remove'">
            <Button type="link" size="small" @click="() => removeFile(record.uid)">{{ copy.video.remove }}</Button>
          </template>
        </template>
      </Table>
      <Alert v-if="files.length > 0 && !canSubmit" type="info" :show-icon="false" :title="copy.video.assignEveryVideo" />
      <p class="hint">{{ copy.video.supportedVideoFormats }}</p>
    </div>
  </Modal>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useQuery } from '@tanstack/vue-query'
import { Alert, Button, Modal, RadioGroup, Select, Table, Upload } from 'antdv-next'
import type { Translation } from '../../i18n'
import { listVideoMissions, listVideoProjects, type VideoMissionOption } from '../../api'

type SelectedVideoFile = {
  uid: string
  name: string
  originFileObj?: File & { uid: string; lastModifiedDate: Date }
} & Partial<File>

interface ArchiveTarget {
  project_uuid: string
  mission_uuid: string
}

const props = defineProps<{ open: boolean; busy: boolean; copy: Translation }>()
const emit = defineEmits<{
  'update:open': [value: boolean]
  submit: [
    type: 'single' | 'folder',
    files: SelectedVideoFile[],
    assignments: ({ uid: string } & ArchiveTarget)[],
  ]
}>()

const type = ref<'single' | 'folder'>('folder')
const files = ref<SelectedVideoFile[]>([])
const targets = ref<Record<string, Partial<ArchiveTarget>>>({})
const defaultProject = ref<string>()
const defaultMission = ref<string>()
const missionsByProject = ref<Record<string, VideoMissionOption[]>>({})
const loadingProjects = useQuery({ queryKey: ['video-upload-projects'], queryFn: listVideoProjects })
const options = computed(() => [
  { label: props.copy.video.singleFile, value: 'single' },
  { label: props.copy.video.folder, value: 'folder' },
])
const canSubmit = computed(() => files.value.length > 0
  && !props.busy
  && files.value.every((file) => targets.value[file.uid]?.project_uuid && targets.value[file.uid]?.mission_uuid))

const fileColumns = computed(() => [
  { title: props.copy.video.name, dataIndex: 'name', key: 'name', ellipsis: true },
  { title: props.copy.video.archiveProject, key: 'project', width: 190 },
  { title: props.copy.video.archiveMission, key: 'mission', width: 210 },
  { title: props.copy.video.actions, key: 'remove', width: 80 },
])

watch(type, () => {
  files.value = []
  targets.value = {}
})
watch(() => props.open, (open) => {
  if (open) {
    type.value = 'folder'
    files.value = []
    targets.value = {}
  }
})

function holdUpload() {
  return false
}

function updateFiles(info: { fileList: SelectedVideoFile[] }) {
  const nextFiles = type.value === 'single' ? info.fileList.slice(-1) : info.fileList
  const nextTargets: Record<string, Partial<ArchiveTarget>> = {}
  for (const file of nextFiles) {
    nextTargets[file.uid] = targets.value[file.uid] ?? {
      project_uuid: defaultProject.value,
      mission_uuid: defaultMission.value,
    }
  }
  files.value = nextFiles
  targets.value = nextTargets
}

async function loadMissions(projectUuid: string) {
  if (missionsByProject.value[projectUuid]) return missionsByProject.value[projectUuid]
  const result = await listVideoMissions(projectUuid)
  missionsByProject.value = { ...missionsByProject.value, [projectUuid]: result.missions }
  return result.missions
}

async function updateFileProject(uid: string, projectUuid?: string) {
  targets.value = {
    ...targets.value,
    [uid]: { project_uuid: projectUuid, mission_uuid: undefined },
  }
  if (projectUuid) await loadMissions(projectUuid)
}

function updateFileMission(uid: string, missionUuid?: string) {
  targets.value = {
    ...targets.value,
    [uid]: { ...targets.value[uid], mission_uuid: missionUuid },
  }
}

async function updateDefaultProject(projectUuid?: string) {
  defaultProject.value = projectUuid
  defaultMission.value = undefined
  if (projectUuid) await loadMissions(projectUuid)
}

function applyDefaultToAll() {
  if (!defaultProject.value || !defaultMission.value) return
  targets.value = Object.fromEntries(files.value.map((file) => [file.uid, {
    project_uuid: defaultProject.value,
    mission_uuid: defaultMission.value,
  }]))
}

function removeFile(uid: string) {
  files.value = files.value.filter((file) => file.uid !== uid)
  const nextTargets = { ...targets.value }
  delete nextTargets[uid]
  targets.value = nextTargets
}

function submit() {
  if (!canSubmit.value) return
  const assignments = files.value.map((file) => ({
    uid: file.uid,
    project_uuid: targets.value[file.uid].project_uuid!,
    mission_uuid: targets.value[file.uid].mission_uuid!,
  }))
  emit('submit', type.value, [...files.value], assignments)
  emit('update:open', false)
}
</script>

<style scoped>
.upload-dialog-content {
  display: grid;
  gap: 10px;
  padding: 4px 0 8px;
}

.default-target-controls {
  display: grid;
  grid-template-columns: minmax(160px, 1fr) minmax(160px, 1fr) auto;
  align-items: center;
  gap: 8px;
}

.upload-file-table {
  overflow: hidden;
  border: 1px solid #eceef3;
  border-radius: 6px;
}

.upload-file-table :deep(.ant-select) {
  width: 100%;
}

@media (max-width: 680px) {
  .default-target-controls {
    grid-template-columns: 1fr;
  }
}

.field-label {
  color: #333;
  font-weight: 500;
}

.upload-dialog-content :deep(.ant-upload-list) {
  max-height: min(48vh, 440px);
  overflow-y: auto;
  padding-right: 8px;
}

.upload-dialog-content :deep(.ant-upload-list-item) {
  margin-top: 4px;
}

.hint {
  margin: 0;
  color: #858b99;
  font-size: 12px;
}
</style>

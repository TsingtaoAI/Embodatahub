<template>
  <section class="vlm-page">
    <header class="vlm-heading">
      <Typography.Title :level="2">{{ copy.topbar.vlmSettings }}</Typography.Title>
      <Typography.Paragraph type="secondary">
        {{ copy.vlm.description }}
      </Typography.Paragraph>
    </header>

    <Alert
      v-if="!projectId"
      type="warning"
      show-icon
      :title="copy.vlm.projectRequired"
    />
    <Alert v-if="error" type="error" show-icon :title="error" />

    <Spin :spinning="loading">
      <Space class="vlm-settings" direction="vertical" size="large">
        <Card class="vlm-card" :title="copy.vlm.providerSection">
          <Form layout="vertical" :disabled="!projectId || saving">
            <FormItem>
              <Space class="vlm-enable" align="start">
                <Switch
                  :checked="settings.enabled"
                  :aria-label="copy.vlm.enable"
                  @update:checked="emit('update', { enabled: Boolean($event) })"
                />
                <Space direction="vertical" size="small">
                  <Typography.Text strong>{{ copy.vlm.enable }}</Typography.Text>
                  <Typography.Text type="secondary">
                    {{ copy.vlm.enabledDescription }}
                  </Typography.Text>
                </Space>
              </Space>
            </FormItem>

            <Row :gutter="[24, 0]">
              <Col :xs="24" :md="12">
                <FormItem :label="copy.vlm.provider">
                  <Select
                    :value="settings.provider"
                    :options="providerOptions"
                    @update:value="emit('update', { provider: String($event) })"
                  />
                </FormItem>
              </Col>
              <Col :xs="24" :md="12">
                <FormItem :label="copy.vlm.model">
                  <Input
                    :value="settings.model"
                    :aria-label="copy.vlm.modelAria"
                    @update:value="emit('update', { model: $event })"
                  />
                </FormItem>
              </Col>
              <Col :xs="24" :md="12">
                <FormItem :label="copy.vlm.apiBaseUrl">
                  <Input
                    :value="settings.api_base_url ?? ''"
                    aria-label="VLM API Base URL"
                    placeholder="https://api.openai.com/v1"
                    @update:value="emit('update', { api_base_url: $event || null })"
                  />
                </FormItem>
              </Col>
              <Col :xs="24" :md="12">
                <FormItem :label="copy.vlm.apiKey">
                  <InputPassword
                    :value="settings.api_key ?? ''"
                    aria-label="VLM API Key"
                    :placeholder="
                      settings.api_key_configured
                        ? copy.vlm.apiKeyConfiguredPlaceholder
                        : copy.vlm.apiKeyPlaceholder
                    "
                    @update:value="emit('update', { api_key: $event || null })"
                  />
                </FormItem>
              </Col>
              <Col :xs="24">
                <Alert type="info" show-icon :title="copy.vlm.apiKeySecurity" />
              </Col>
            </Row>
          </Form>
        </Card>

        <Card class="vlm-card" :title="copy.vlm.evaluationSection">
          <Form layout="vertical" :disabled="!projectId || saving">
            <Row :gutter="[24, 0]">
              <Col :xs="24" :md="8">
                <FormItem :label="copy.vlm.sampleFrames" :help="copy.vlm.sampleFramesHelp">
                  <InputNumber
                    :value="settings.sample_frames"
                    :min="1"
                    :max="12"
                    aria-label="VLM Sample Frames"
                    @update:value="emit('update', { sample_frames: Number($event) })"
                  />
                </FormItem>
              </Col>
              <Col :xs="24">
                <FormItem :label="copy.vlm.prompt" :help="copy.vlm.promptHelp">
                  <TextArea
                    :value="settings.prompt"
                    aria-label="VLM Prompt"
                    :rows="8"
                    @update:value="emit('update', { prompt: String($event) })"
                  />
                </FormItem>
              </Col>
            </Row>
          </Form>
        </Card>

        <Card class="vlm-card" :title="copy.vlm.promptTemplatesTitle">
          <Space direction="vertical" size="middle" style="width: 100%">
            <Alert
              v-if="settings.enabled && !activePromptExists"
              type="warning"
              show-icon
              :title="copy.vlm.activePromptRequired"
            />
            <Typography.Paragraph type="secondary">
              {{ copy.vlm.promptTemplatesHelp }}
            </Typography.Paragraph>
            <Alert v-if="promptError" type="error" show-icon :title="promptError" />
            <Form layout="vertical" :disabled="!projectId || promptBusy">
              <Row :gutter="[24, 0]">
                <Col :xs="24" :md="8">
                  <FormItem :label="copy.vlm.promptTemplateVersion">
                    <Input
                      v-model:value="promptVersion"
                      :placeholder="copy.vlm.promptTemplateVersionPlaceholder"
                    />
                  </FormItem>
                </Col>
                <Col :xs="24">
                  <FormItem :label="copy.vlm.promptTemplateContent">
                    <TextArea
                      v-model:value="promptContent"
                      aria-label="Prompt template content"
                      :rows="8"
                    />
                  </FormItem>
                </Col>
              </Row>
              <Button
                type="primary"
                :disabled="!promptVersion.trim() || !promptContent.trim()"
                :loading="promptBusy"
                @click="registerPrompt"
              >
                {{ copy.vlm.registerPromptTemplate }}
              </Button>
            </Form>
            <Table
              :columns="promptColumns"
              :data-source="promptVersions"
              :loading="promptLoading"
              :pagination="false"
              size="small"
              row-key="version"
            >
              <template #bodyCell="{ column, record }">
                <template v-if="column.key === 'status'">
                  <Tag :color="record.status === 'active' ? 'green' : 'default'">
                    {{ record.status }}
                  </Tag>
                </template>
                <template v-else-if="column.key === 'content_hash'">
                  <Typography.Text :title="record.content_hash">
                    {{ record.content_hash.slice(0, 16) }}
                  </Typography.Text>
                </template>
                <template v-else-if="column.key === 'actions'">
                  <Button
                    size="small"
                    :disabled="promptBusy"
                    @click="emit('setPromptActive', record.version, record.status !== 'active')"
                  >
                    {{
                      record.status === 'active'
                        ? copy.vlm.deactivatePromptTemplate
                        : copy.vlm.activatePromptTemplate
                    }}
                  </Button>
                </template>
              </template>
            </Table>
            <Empty v-if="!promptLoading && promptVersions.length === 0" :description="copy.vlm.noPromptTemplates" />
          </Space>
        </Card>

        <footer v-if="projectId" class="vlm-actions">
          <Space>
            <Tag v-if="dirty" color="orange">{{ copy.vlm.unsavedChanges }}</Tag>
            <Typography.Text v-else type="secondary">{{ copy.vlm.savedChanges }}</Typography.Text>
          </Space>
          <Space>
            <Button :disabled="!dirty || saving" @click="emit('discard')">
              {{ copy.vlm.discardChanges }}
            </Button>
            <Button
              type="primary"
              :disabled="!dirty || loading"
              :loading="saving"
              @click="emit('save')"
            >
              {{ copy.vlm.saveChanges }}
            </Button>
          </Space>
        </footer>
      </Space>
    </Spin>
  </section>
</template>

<script setup lang="ts">
import {
  Alert,
  Button,
  Card,
  Col,
  Empty,
  Form,
  FormItem,
  Input,
  InputNumber,
  InputPassword,
  Row,
  Select,
  Space,
  Spin,
  Switch,
  Table,
  Tag,
  TextArea,
  Typography,
} from 'antdv-next'
import { computed, ref } from 'vue'
import type { Translation } from '../i18n'
import type { VlmSettings } from '../api'
import type { PromptTemplateRevision } from '../api/promptTemplates'

const props = defineProps<{
  copy: Translation
  settings: VlmSettings
  projectId: string | null
  loading: boolean
  saving: boolean
  dirty: boolean
  error: string | null
  promptVersions: PromptTemplateRevision[]
  promptLoading: boolean
  promptBusy: boolean
  promptError: string | null
}>()

const emit = defineEmits<{
  update: [changes: Partial<VlmSettings>]
  save: []
  discard: []
  registerPrompt: [version: string, content: string]
  setPromptActive: [version: string, active: boolean]
}>()

const promptVersion = ref('')
const promptContent = ref('')
const activePromptExists = computed(() =>
  props.promptVersions.some((item) => item.status === 'active'),
)
const promptColumns = computed(() => [
  { title: props.copy.vlm.promptTemplateVersion, dataIndex: 'version', key: 'version' },
  { title: props.copy.vlm.promptTemplateStatus, dataIndex: 'status', key: 'status' },
  { title: 'SHA-256', dataIndex: 'content_hash', key: 'content_hash' },
  { title: '', key: 'actions' },
])

function registerPrompt() {
  if (!promptVersion.value.trim() || !promptContent.value.trim()) return
  emit('registerPrompt', promptVersion.value.trim(), promptContent.value)
}

const providerOptions = [
  { value: 'OpenAI', label: 'OpenAI' },
  { value: 'Gemini', label: 'Gemini' },
  { value: 'Local', label: 'Local / compatible API' },
]
</script>

<style scoped>
.vlm-page {
  display: grid;
  gap: 20px;
  width: min(100%, 1120px);
  margin: 0 auto;
  padding: 32px 24px 48px;
}

.vlm-heading :deep(h2) {
  margin: 0 0 4px;
}

.vlm-heading :deep(p) {
  margin: 0;
}

.vlm-settings {
  display: flex;
  width: 100%;
}

.vlm-card {
  width: 100%;
}

.vlm-enable {
  align-items: flex-start;
}

.vlm-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding-top: 4px;
}
</style>

<script setup lang="ts">
import {
  Alert,
  Button,
  Card,
  Col,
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
  Tag,
  TextArea,
  Typography,
} from 'antdv-next'
import type { Translation } from '../i18n'
import type { VlmSettings } from '../api'

const props = defineProps<{
  copy: Translation
  settings: VlmSettings
  projectId: string | null
  loading: boolean
  saving: boolean
  dirty: boolean
  error: string | null
}>()

const emit = defineEmits<{
  update: [changes: Partial<VlmSettings>]
  save: []
  discard: []
}>()

const providerOptions = [
  { value: 'OpenAI', label: 'OpenAI' },
  { value: 'Gemini', label: 'Gemini' },
  { value: 'Local', label: 'Local / compatible API' },
]
</script>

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

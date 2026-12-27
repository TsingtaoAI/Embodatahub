import { computed, type Ref } from 'vue'
import { useMutation, useQuery, useQueryClient } from '@tanstack/vue-query'
import type { Project } from '../api'
import {
  getPromptTemplates,
  LABEL_TIMELINE_PROMPT_ID,
  registerPromptTemplate,
  setPromptTemplateActive,
} from '../api/promptTemplates'

export function usePromptTemplates(project: Ref<Project | null>, active: Ref<boolean>) {
  const queryClient = useQueryClient()
  const query = useQuery({
    queryKey: computed(() => ['prompt-templates', project.value?.id]),
    queryFn: () => getPromptTemplates(project.value!.id),
    enabled: computed(() => Boolean(project.value && active.value)),
  })
  const versions = computed(() => {
    const template = query.data.value?.templates.find(
      (item) => item.template_id === LABEL_TIMELINE_PROMPT_ID,
    )
    return Object.entries(template?.versions ?? {})
      .map(([version, revision]) => ({
        template_id: LABEL_TIMELINE_PROMPT_ID,
        version,
        ...revision,
      }))
      .sort((left, right) => right.version.localeCompare(left.version))
  })
  const registerMutation = useMutation({
    scope: { id: 'prompt-template-lifecycle' },
    mutationFn: ({ version, content }: { version: string; content: string }) =>
      registerPromptTemplate(project.value!.id, {
        template_id: LABEL_TIMELINE_PROMPT_ID,
        version,
        content,
      }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['prompt-templates'] }),
  })
  const activationMutation = useMutation({
    scope: { id: 'prompt-template-lifecycle' },
    mutationFn: ({ version, active }: { version: string; active: boolean }) =>
      setPromptTemplateActive(project.value!.id, version, active),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['prompt-templates'] }),
  })

  function register(version: string, content: string) {
    if (!project.value || registerMutation.isPending.value) return
    registerMutation.mutate({ version, content })
  }

  function setActive(version: string, value: boolean) {
    if (!project.value || activationMutation.isPending.value) return
    activationMutation.mutate({ version, active: value })
  }

  return {
    query,
    versions,
    busy: computed(
      () => registerMutation.isPending.value || activationMutation.isPending.value,
    ),
    error: computed(() => {
      const error = registerMutation.error.value ?? activationMutation.error.value ?? query.error.value
      return error instanceof Error ? error.message : null
    }),
    register,
    setActive,
  }
}

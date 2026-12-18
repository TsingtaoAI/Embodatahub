<template>
  <Modal
      :open="true"
      :title="props.copy.pathPicker.browse"
      :ok-text="props.copy.pathPicker.choose"
      :cancel-text="props.copy.pathPicker.cancel"
      :ok-button-props="{ disabled: !listing.data.value || listing.isFetching.value }"
      @ok="selectCurrentDirectory"
      @cancel="emit('close')"
    >
      <Button
        :disabled="!listing.data.value?.parent"
        @click="path = listing.data.value?.parent ?? path"
      >
        {{ props.copy.pathPicker.up }}
      </Button>
      <nav :aria-label="props.copy.pathPicker.location">
        <Button type="link" @click="path = '/'">{{ props.copy.pathPicker.root }}</Button>
        <Button
          v-for="segment in segments"
          :key="segment.path"
          type="link"
          @click="() => path = segment.path"
        >
          {{ segment.name }}
        </Button>
      </nav>
      <p v-if="listing.isPending.value" role="status">{{ props.copy.pathPicker.loading }}</p>
      <p v-if="listing.error.value" role="alert">{{ listing.error.value.message }}</p>
      <p v-if="listing.data.value && listing.data.value.entries.length === 0">
        {{ props.copy.pathPicker.empty }}
      </p>
      <ul :aria-label="props.copy.pathPicker.browse">
        <li v-for="entry in listing.data.value?.entries" :key="entry.path">
          <Button type="link" @click="() => choose(entry)">
            {{ entry.kind === 'dir' ? '📁' : '🧩' }} {{ entry.name }}
            <small v-if="entry.has_fieldmap">{{ props.copy.pathPicker.hasFieldmap }}</small>
          </Button>
        </li>
      </ul>
      <p v-if="listing.data.value?.truncated">{{ props.copy.pathPicker.truncated }}</p>
    </Modal>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { useQuery } from '@tanstack/vue-query'
import { Button, Modal } from 'antdv-next'
import { listDirectory, type FsEntry } from '../api'
import type { Translation } from '../i18n'

const props = defineProps<{ initialPath: string; copy: Translation }>()
const emit = defineEmits<{ select: [path: string]; close: [] }>()
const path = ref(props.initialPath.trim())
const listing = useQuery({
  queryKey: ['fs-list', path],
  queryFn: () => listDirectory(path.value),
  enabled: true,
  retry: false,
})
const segments = computed(() => {
  let current = ''
  return (listing.data.value?.path ?? path.value)
    .split('/')
    .filter(Boolean)
    .map((name) => ({ name, path: (current += `/${name}`) }))
})
function selectCurrentDirectory() {
  if (!listing.data.value) return
  emit('select', listing.data.value.path)
}

function choose(entry: FsEntry) {
  if (entry.kind === 'dir') path.value = entry.path
  else {
    emit('select', entry.path)
  }
}
</script>

<style scoped>
ul {
  max-height: 45vh;
  overflow: auto;
  list-style: none;
  padding: 0;
}
</style>

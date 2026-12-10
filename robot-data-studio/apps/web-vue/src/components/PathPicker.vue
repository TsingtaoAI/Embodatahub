<script setup lang="ts">
import { ref } from 'vue'
import { Button, Input } from 'antdv-next'
import type { Translation } from '../i18n'
import DirectoryPickerDialog from './DirectoryPickerDialog.vue'

defineProps<{ modelValue: string; label: string; copy: Translation }>()
const emit = defineEmits<{ 'update:modelValue': [value: string] }>()
const isDialogOpen = ref(false)

function selectPath(path: string) {
  emit('update:modelValue', path)
  isDialogOpen.value = false
}
</script>

<template>
  <div class="path-picker">
    <label>
      <span>{{ label }}</span>
      <Input
        :value="modelValue"
        :aria-label="label"
        @update:value="emit('update:modelValue', $event)"
      />
    </label>
    <Button :aria-expanded="isDialogOpen" @click="isDialogOpen = true">
      {{ copy.pathPicker.browse }}
    </Button>
    <DirectoryPickerDialog
      v-if="isDialogOpen"
      :initial-path="modelValue"
      :copy="copy"
      @select="selectPath"
      @close="isDialogOpen = false"
    />
  </div>
</template>

<style scoped>
.path-picker {
  display: flex;
  align-items: end;
  gap: 8px;
}

.path-picker label {
  flex: 1;
  display: grid;
  gap: 6px;
}
</style>

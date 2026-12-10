<script setup lang="ts">
defineProps<{
  label: string
  modelValue: string | null
  options: string[]
}>()

const emit = defineEmits<{ 'update:modelValue': [value: string] }>()

function updateValue(event: Event) {
  emit('update:modelValue', (event.target as HTMLSelectElement).value)
}
</script>

<template>
  <label class="dataset-field">
    <span>{{ label }}</span>
    <select :aria-label="label" :value="modelValue ?? ''" @change="updateValue">
      <option value="">—</option>
      <option v-for="option in options" :key="option" :value="option">
        {{ option }}
      </option>
    </select>
  </label>
</template>

<style scoped>
.dataset-field {
  display: grid;
  gap: 6px;
  margin-top: 12px;
}
</style>

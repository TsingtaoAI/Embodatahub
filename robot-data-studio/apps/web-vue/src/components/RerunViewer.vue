<template>
  <div class="rerun-shell">
    <div ref="host" class="rerun-host" />
  </div>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue'
import { WebViewer } from '@rerun-io/web-viewer'

const props = defineProps<{ recordingUrl: string }>()
const host = ref<HTMLDivElement | null>(null)

watch(
  [host, () => props.recordingUrl],
  ([element, recordingUrl], _previous, onCleanup) => {
    if (!element) return

    const viewer = new WebViewer()
    const unsubscribe = viewer.on('recording_open', (event: { recording_id: string }) => {
      viewer.set_active_timeline(event.recording_id, 'episode_time')
    })
    const options = {
      width: '100%',
      height: '100%',
      hide_welcome_screen: true,
      theme: 'light',
      base_url: new URL(`${import.meta.env.BASE_URL}rerun/`, globalThis.location.href).toString(),
    } as const
    const absoluteUrl = new URL(recordingUrl, globalThis.location.href).toString()

    void viewer.start(absoluteUrl, element, options)
    onCleanup(() => {
      unsubscribe()
      viewer.stop()
    })
  },
  { immediate: true },
)
</script>

<style scoped>
.rerun-shell,
.rerun-host {
  width: 100%;
  height: 100%;
}
</style>

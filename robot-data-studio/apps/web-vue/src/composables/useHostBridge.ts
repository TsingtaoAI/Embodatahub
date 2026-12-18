import { onMounted, onUnmounted } from 'vue'

export interface HostContext {
  page: string | null
  dataset: string
  projectUuid: string | null
  projectName: string
  language: 'zh' | 'en' | null
}

export function readHostContext(search: string): HostContext {
  const parameters = new URLSearchParams(search)
  const language = parameters.get('lang')
  return {
    page: parameters.get('page'),
    dataset: parameters.get('dataset') ?? '',
    projectUuid: parameters.get('projectUuid'),
    projectName: parameters.get('projectName') ?? '',
    language: language === 'zh' || language === 'en' ? language : null,
  }
}

export function useHostBridge() {
  function handleMessage(event: MessageEvent) {
    if (event.data?.type !== 'rds-parent-origin' || !event.source) return
    if (!('postMessage' in event.source)) return
    ;(event.source as Window).postMessage({ type: 'rds-ready' }, { targetOrigin: event.origin })
  }

  onMounted(() => { window.addEventListener('message', handleMessage); })
  onUnmounted(() => { window.removeEventListener('message', handleMessage); })
}

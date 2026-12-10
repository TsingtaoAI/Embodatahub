import { createApp, h } from 'vue'
import { readHostContext, useHostBridge } from '../src/composables/useHostBridge'

test('reads the host query parameters', () => {
  expect(
    readHostContext('?page=import&dataset=%2Fdata&projectUuid=abc&projectName=Demo&lang=zh'),
  ).toEqual({
    page: 'import',
    dataset: '/data',
    projectUuid: 'abc',
    projectName: 'Demo',
    language: 'zh',
  })
})

test('responds to the host origin and removes the listener on unmount', () => {
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp({
    setup() {
      useHostBridge()
      return () => h('div')
    },
  })
  app.mount(host)
  const source = { postMessage: vi.fn() }
  window.dispatchEvent(
    new MessageEvent('message', {
      data: { type: 'rds-parent-origin' },
      origin: 'https://example.test',
      source: source as unknown as Window,
    }),
  )
  expect(source.postMessage).toHaveBeenCalledWith(
    { type: 'rds-ready' },
    { targetOrigin: 'https://example.test' },
  )
  app.unmount()
  window.dispatchEvent(
    new MessageEvent('message', {
      data: { type: 'rds-parent-origin' },
      origin: 'https://example.test',
      source: source as unknown as Window,
    }),
  )
  expect(source.postMessage).toHaveBeenCalledTimes(1)
  host.remove()
})

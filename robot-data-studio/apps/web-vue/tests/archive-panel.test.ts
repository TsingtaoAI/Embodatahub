import { createApp } from 'vue'
import ArchivePanel from '../src/components/quality/ArchivePanel.vue'
import { translations } from '../src/i18n'

test('shows failed archive entries and disables archive without a mission', () => {
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(ArchivePanel, {
    copy: translations.en,
    missions: [], missionUuid: null, loading: false, pending: false, checkedCount: 2,
    state: null, error: 'Request failed',
    results: [{ episode_index: 3, status: 'failed', filename: 'file.h5', file_uuid: null, error: 'Permission denied' }],
  })
  app.mount(host)
  expect(host.textContent).toContain('Permission denied')
  expect(host.textContent).toContain('Request failed')
  expect(host.querySelector<HTMLButtonElement>('button')!.disabled).toBe(true)
  app.unmount()
  host.remove()
})

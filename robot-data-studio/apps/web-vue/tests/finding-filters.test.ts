import { createApp } from 'vue'
import FindingFilters from '../src/components/quality/FindingFilters.vue'
import { translations } from '../src/i18n'

test('opens rule details while keeping unavailable filters disabled', () => {
  const host = document.createElement('div')
  document.body.append(host)
  const onOpen = vi.fn()
  const app = createApp(FindingFilters, {
    copy: translations.en,
    selected: ['visual_quality'],
    kinematicsConfigured: false,
    vlmEnabled: false,
    onOpen,
  })
  app.mount(host)
  const visual = [...host.querySelectorAll('button')].find((button) =>
    button.textContent?.trim() === translations.en.filters.visualQuality,
  )!
  visual.click()
  expect(onOpen).toHaveBeenCalledWith('visual_quality')
  const kinematics = host.querySelector<HTMLInputElement>(`input[aria-label="${translations.en.filters.kinematicConsistency}"]`)!
  const vlm = host.querySelector<HTMLInputElement>(`input[aria-label="${translations.en.filters.taskVlmValidity}"]`)!
  expect(kinematics.disabled).toBe(true)
  expect(vlm.disabled).toBe(true)
  app.unmount()
  host.remove()
})

import { createApp, nextTick } from 'vue'
import CleaningRules from '../src/components/quality/CleaningRules.vue'
import { translations } from '../src/i18n'

test('shows default factor weights and emits updated factor weights', async () => {
  const host = document.createElement('div')
  document.body.append(host)
  const onExecutionWeight = vi.fn()
  const app = createApp(CleaningRules, {
    copy: translations.en,
    enabled: ['visual_quality'],
    weights: { visual_quality: 2 },
    executionWeights: { cleanliness: 1, steadiness: 1, efficiency: 1 },
    kinematicsConfigured: false,
    'onUpdate:executionWeight': onExecutionWeight,
  })
  app.mount(host)
  await nextTick()

  const cleanliness = host.querySelector<HTMLInputElement>(
    `input[aria-label="${translations.en.quality.cleanliness}"]`,
  )!
  const steadiness = host.querySelector<HTMLInputElement>(
    `input[aria-label="${translations.en.quality.steadiness}"]`,
  )!
  const efficiency = host.querySelector<HTMLInputElement>(
    `input[aria-label="${translations.en.quality.efficiency}"]`,
  )!
  expect(host.textContent).toContain(translations.en.quality.executionFactorWeights)
  expect(cleanliness.value).toBe('1')
  expect(steadiness.value).toBe('1')
  expect(efficiency.value).toBe('1')
  expect(cleanliness.min).toBe('0.25')
  expect(cleanliness.max).toBe('3')

  efficiency.value = '2.5'
  efficiency.dispatchEvent(new Event('input', { bubbles: true }))
  expect(onExecutionWeight).toHaveBeenCalledWith('efficiency', 2.5)
  app.unmount()
  host.remove()
})

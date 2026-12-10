import { createApp, nextTick } from 'vue'
import { VueQueryPlugin } from '@tanstack/vue-query'
import BenefitPage from '../src/pages/BenefitPage.vue'
import { translations } from '../src/i18n'

async function waitForUpdates() {
  for (let index = 0; index < 15; index += 1) {
    await new Promise((resolve) => setTimeout(resolve, 10))
    await nextTick()
  }
}

test('renders priority and warns about unknown rule codes', async () => {
  const report = {
    total_episodes: 10,
    scored_episodes: 4,
    unknown_codes: ['unknown-rule'],
    rows: [
      {
        code: 'unknown-rule',
        known: false,
        train_impact: 'C',
        severity: 'warn',
        affected_episodes: 2,
        prevalence: 0.2,
        repair_cost: 3,
        fixability: 'manual',
        priority: 1.5,
        note: 'Review data',
        sample_messages: ['Example'],
      },
    ],
  }
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(report))))
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(BenefitPage, { copy: translations.en, projectId: 'project' })
  app.use(VueQueryPlugin)
  app.mount(host)
  await waitForUpdates()
  expect(host.textContent).toContain('unknown-rule')
  expect(host.textContent).toContain('20%')
  expect(host.textContent).toContain('1.5')
  expect(host.textContent).toContain('Review data')
  app.unmount()
  host.remove()
  vi.unstubAllGlobals()
})

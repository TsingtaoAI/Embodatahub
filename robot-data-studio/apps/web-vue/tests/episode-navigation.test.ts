import { createApp, nextTick } from 'vue'
import EpisodeNavigation from '../src/components/quality/EpisodeNavigation.vue'
import { translations } from '../src/i18n'

test('groups scored episodes and selects a visible folder independently', async () => {
  const host = document.createElement('div')
  document.body.append(host)
  const onUpdate = vi.fn()
  const app = createApp(EpisodeNavigation, {
    copy: translations.en,
    episodes: [{ episode_index: 1 }, { episode_index: 2 }],
    summary: {
      results: [
        { episode_index: 1, status: 'review' },
        { episode_index: 2, status: 'passed' },
      ],
    },
    selected: 1,
    checked: [],
    search: '',
    'onUpdate:checked': onUpdate,
  })
  app.mount(host)
  const reviewFolder = host.querySelector<HTMLInputElement>(
    `input[aria-label="${translations.en.status.review}"]`,
  )!
  reviewFolder.click()
  expect(onUpdate).toHaveBeenCalledWith([1])
  const collapse = [...host.querySelectorAll('button')].find((button) =>
    button.textContent?.includes(translations.en.status.review),
  )!
  collapse.click()
  await nextTick()
  expect(collapse.getAttribute('aria-expanded')).toBe('false')
  expect(host.querySelector('input[aria-label="Select episode 1"]')).toBeNull()
  expect(host.querySelector('input[aria-label="Select episode 2"]')).not.toBeNull()
  app.unmount()
  host.remove()
})

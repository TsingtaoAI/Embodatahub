if (!window.matchMedia) {
  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    value: vi.fn().mockImplementation((query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addListener: vi.fn(),
      removeListener: vi.fn(),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(),
    })),
  })
}

import { createApp, nextTick } from 'vue'
import ProvenanceDeclarationEditor from '../src/components/ProvenanceDeclarationEditor.vue'
import { translations } from '../src/i18n'

async function waitForUpdates() {
  for (let index = 0; index < 15; index += 1) {
    await new Promise((resolve) => setTimeout(resolve, 10))
    await nextTick()
  }
}

function mount(origin: 'real' | 'synthetic' | 'mixed') {
  const host = document.createElement('div')
  document.body.append(host)
  const onProvenance = vi.fn()
  const onSignals = vi.fn()
  const app = createApp(ProvenanceDeclarationEditor, {
    origin,
    copy: translations.en,
    onProvenance,
    onSignals,
  })
  app.mount(host)
  return { host, app, onProvenance, onSignals }
}

function setInput(host: HTMLElement, ariaLabel: string, value: string) {
  const input = host.querySelector<HTMLInputElement>(`input[aria-label="${ariaLabel}"]`)!
  input.value = value
  input.dispatchEvent(new Event('input', { bubbles: true }))
}

test('builds a provenance document from the synthetic generator form', async () => {
  const { host, app, onProvenance } = mount('synthetic')
  await waitForUpdates()
  expect(host.textContent).toContain(translations.en.import.generatorsRequiredHint)

  setInput(host, `${translations.en.import.generatorFieldName} 1`, 'sim-kit')
  setInput(host, `${translations.en.import.generatorFieldVersion} 1`, '2.3')
  setInput(host, `${translations.en.import.generatorFieldRefs} 1`, 'sim-scene-a, sim-scene-b')
  await waitForUpdates()

  const latest = JSON.parse(onProvenance.mock.calls.at(-1)![0]) as Record<string, unknown>
  expect(latest).toEqual({
    schema_version: '1.0',
    asset_type: 'dataset',
    asset_id: '',
    source: 'synthetic',
    generators: [
      { name: 'sim-kit', version: '2.3', asset_refs: ['sim-scene-a', 'sim-scene-b'] },
    ],
    signals: [],
  })
  expect(host.textContent).not.toContain(translations.en.import.generatorsRequiredHint)
  app.unmount()
  host.remove()
})

test('prefills common real signal declarations and keeps the optional document empty', async () => {
  const { host, app, onProvenance, onSignals } = mount('real')
  await waitForUpdates()

  expect(host.querySelectorAll('.signal-row')).toHaveLength(2)
  expect(onSignals.mock.calls.at(-1)![0]).toBe(
    '{"observation.state":"recorded","action":"recorded"}',
  )
  expect(onProvenance.mock.calls.at(-1)![0]).toBe('')
  expect(host.textContent).not.toContain(translations.en.import.signalsRequiredHint)
  app.unmount()
  host.remove()
})

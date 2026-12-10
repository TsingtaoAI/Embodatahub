import { createApp, nextTick } from 'vue'
import { VueQueryPlugin } from '@tanstack/vue-query'
import ImportPage from '../src/pages/ImportPage.vue'
import { translations } from '../src/i18n'

const api = vi.hoisted(() => ({
  listDatasetPaths: vi.fn(), listFormats: vi.fn(), uploadDataset: vi.fn(),
}))
vi.mock('../src/api', async (original) => ({ ...(await original<typeof import('../src/api')>()), ...api }))

async function waitForUpdates() {
  for (let index = 0; index < 12; index += 1) {
    await new Promise((resolve) => setTimeout(resolve, 10))
    await nextTick()
  }
}

test('accepts a dropped file and updates the dataset path after upload', async () => {
  api.listDatasetPaths.mockResolvedValue([])
  api.listFormats.mockResolvedValue([])
  api.uploadDataset.mockImplementation(async (_file, onProgress) => {
    onProgress(50)
    return { path: '/uploaded/sample.h5' }
  })
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(ImportPage, {
    copy: translations.en, initialPath: '', projectUuid: null, projectName: '',
  })
  app.use(VueQueryPlugin)
  app.mount(host)
  await waitForUpdates()
  const file = new File(['contents'], 'sample.h5')
  const event = new Event('drop', { bubbles: true, cancelable: true })
  Object.defineProperty(event, 'dataTransfer', { value: { files: [file], items: [{}] } })
  host.querySelector('.upload-zone')!.dispatchEvent(event)
  await waitForUpdates()
  expect(api.uploadDataset).toHaveBeenCalledWith(file, expect.any(Function))
  const path = host.querySelector<HTMLInputElement>(`input[aria-label="${translations.en.import.datasetPath}"]`)
  expect(path?.value).toBe('/uploaded/sample.h5')
  expect(host.textContent).toContain(translations.en.import.uploadSuccess)
  app.unmount()
  host.remove()
})

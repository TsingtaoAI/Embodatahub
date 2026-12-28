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
import { VueQueryPlugin } from '@tanstack/vue-query'
import ImportPage from '../src/pages/ImportPage.vue'
import { translations } from '../src/i18n'

const api = vi.hoisted(() => ({
  listDatasetPaths: vi.fn(), listFormats: vi.fn(), uploadDataset: vi.fn(),
}))
vi.mock('../src/api', async (original) => ({ ...(await original<typeof import('../src/api')>()), ...api }))

async function waitForUpdates() {
  for (let index = 0; index < 15; index += 1) {
    await new Promise((resolve) => setTimeout(resolve, 10))
    await nextTick()
  }
}

async function chooseSource(host: HTMLElement, label: string) {
  const selector = host.querySelector('.import-provenance .ant-select-selector') ?? host.querySelector('.import-provenance .ant-select')
  selector!.dispatchEvent(new MouseEvent('mousedown', { bubbles: true }))
  await waitForUpdates()
  const option = [...document.querySelectorAll('.ant-select-item-option')].find(
    (item) => item.textContent?.trim() === label,
  ) as HTMLElement | undefined
  option!.click()
  await waitForUpdates()
}

function mount(host: HTMLElement) {
  const app = createApp(ImportPage, {
    copy: translations.en, initialPath: '', projectUuid: null, projectName: '',
  })
  app.use(VueQueryPlugin)
  app.mount(host)
  return app
}

test('requires a data source before uploading and accepts mcap files', async () => {
  api.listDatasetPaths.mockResolvedValue([])
  api.listFormats.mockResolvedValue([])
  const host = document.createElement('div')
  document.body.append(host)
  const app = mount(host)
  await waitForUpdates()

  const fileInput = host.querySelector<HTMLInputElement>('input[type="file"][accept]')!
  expect(fileInput.accept).toContain('.mcap')
  const uploadButtons = [...host.querySelectorAll('button')].filter((button) =>
    ['选择文件', '选择文件夹'].includes(button.textContent?.trim() ?? ''),
  )
  expect(uploadButtons).toHaveLength(2)
  expect(uploadButtons.every((button) => button.disabled)).toBe(true)
  expect(host.textContent).toContain(translations.en.import.chooseSourceBeforeUpload)

  const file = new File(['contents'], 'demo.mcap')
  const event = new Event('drop', { bubbles: true, cancelable: true })
  Object.defineProperty(event, 'dataTransfer', { value: { files: [file], items: [{}] } })
  host.querySelector('.upload-zone')!.dispatchEvent(event)
  await waitForUpdates()
  expect(api.uploadDataset).not.toHaveBeenCalled()
  expect(host.textContent).toContain(translations.en.import.chooseSourceBeforeUpload)

  app.unmount()
  host.remove()
})

test('uploads a dropped mcap file after choosing a source and updates the dataset path', async () => {
  api.listDatasetPaths.mockResolvedValue([])
  api.listFormats.mockResolvedValue([])
  api.uploadDataset.mockImplementation(async (_file, _provenance, onProgress) => {
    onProgress(50)
    return { path: '/uploaded/sample.mcap' }
  })
  const host = document.createElement('div')
  document.body.append(host)
  const app = mount(host)
  await waitForUpdates()
  expect(host.querySelector('textarea[aria-label="Dataset provenance document JSON"]')).toBeNull()
  await chooseSource(host, translations.en.import.sourceReal)

  const uploadButtons = [...host.querySelectorAll('button')].filter((button) =>
    ['选择文件', '选择文件夹'].includes(button.textContent?.trim() ?? ''),
  )
  expect(uploadButtons.every((button) => button.disabled)).toBe(false)

  const file = new File(['contents'], 'sample.mcap')
  const event = new Event('drop', { bubbles: true, cancelable: true })
  Object.defineProperty(event, 'dataTransfer', { value: { files: [file], items: [{}] } })
  host.querySelector('.upload-zone')!.dispatchEvent(event)
  await waitForUpdates()
  expect(api.uploadDataset).toHaveBeenCalledWith(
    file,
    {
      origin: 'real',
      provenanceJson: '',
      signalsJson: '{"observation.state":"recorded","action":"recorded"}',
    },
    expect.any(Function),
  )
  const path = host.querySelector<HTMLInputElement>(`input[aria-label="${translations.en.import.datasetPath}"]`)
  expect(path?.value).toBe('/uploaded/sample.mcap')
  expect(host.textContent).toContain(translations.en.import.uploadSuccess)
  expect(host.textContent).toContain(translations.en.import.selectedDataset)
  expect(host.textContent).toContain(translations.en.import.selectedFromUpload)
  expect(host.textContent).not.toContain(translations.en.import.metadataHelp)
  app.unmount()
  host.remove()
})

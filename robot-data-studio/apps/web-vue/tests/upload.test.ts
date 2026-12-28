import { createApp, h } from 'vue'
import { useDatasetUpload } from '../src/composables/useDatasetUpload'

const api = vi.hoisted(() => ({ uploadDataset: vi.fn(), uploadFolder: vi.fn() }))
vi.mock('../src/api', async (original) => ({ ...(await original<typeof import('../src/api')>()), ...api }))

function fileList(files: File[]) {
  return Object.assign(files, { item: (index: number) => files[index] ?? null }) as unknown as FileList
}

test('uploads a folder with its relative root and reports progress', async () => {
  const file = new File(['data'], 'sample.h5')
  Object.defineProperty(file, 'webkitRelativePath', { value: 'dataset/sub/sample.h5' })
  api.uploadFolder.mockImplementation(async (_files, _name, _provenance, onProgress) => {
    onProgress(65)
    return { path: '/uploaded/dataset' }
  })
  const onUploaded = vi.fn()
  let state!: ReturnType<typeof useDatasetUpload>
  const app = createApp({ setup() { state = useDatasetUpload(onUploaded); return () => h('div') } })
  app.mount(document.createElement('div'))
  await state.upload(fileList([file]), true, { origin: 'real', signalsJson: '{"action":"recorded"}' })
  expect(api.uploadFolder).toHaveBeenCalledWith(
    [file],
    'dataset',
    { origin: 'real', signalsJson: '{"action":"recorded"}' },
    expect.any(Function),
  )
  expect(state.progress.value).toBe(100)
  expect(onUploaded).toHaveBeenCalledWith('/uploaded/dataset')
  app.unmount()
})

test('exposes an upload error and does not change the selected path', async () => {
  api.uploadDataset.mockRejectedValue(new Error('Upload failed'))
  const onUploaded = vi.fn()
  let state!: ReturnType<typeof useDatasetUpload>
  const app = createApp({ setup() { state = useDatasetUpload(onUploaded); return () => h('div') } })
  app.mount(document.createElement('div'))
  await state.upload(fileList([new File(['data'], 'sample.h5')]), false, { origin: 'real' })
  expect(state.error.value).toBe('Upload failed')
  expect(state.uploading.value).toBe(false)
  expect(onUploaded).not.toHaveBeenCalled()
  app.unmount()
})

import { createApp, h, nextTick, ref } from 'vue'
import RerunViewer from '../src/components/RerunViewer.vue'

const viewer = vi.hoisted(() => ({
  start: vi.fn().mockResolvedValue(undefined),
  stop: vi.fn(),
  unsubscribe: vi.fn(),
  setTimeline: vi.fn(),
  on: vi.fn(),
}))

vi.mock('@rerun-io/web-viewer', () => ({
  WebViewer: class {
    start = viewer.start
    stop = viewer.stop
    set_active_timeline = viewer.setTimeline
    on = viewer.on
  },
}))

beforeEach(() => {
  vi.clearAllMocks()
  viewer.on.mockReturnValue(viewer.unsubscribe)
})

test('starts the viewer, switches recordings and cleans up on unmount', async () => {
  const host = document.createElement('div')
  document.body.append(host)
  const recordingUrl = ref('/api/artifacts/first.rrd')
  const app = createApp({
    setup: () => () => h(RerunViewer, { recordingUrl: recordingUrl.value }),
  })
  app.mount(host)
  await nextTick()

  expect(viewer.start).toHaveBeenCalledWith(
    new URL('/api/artifacts/first.rrd', window.location.href).toString(),
    expect.any(HTMLDivElement),
    expect.objectContaining({
      base_url: new URL(`${import.meta.env.BASE_URL}rerun/`, window.location.href).toString(),
    }),
  )
  const recordingOpen = viewer.on.mock.calls[0][1]
  recordingOpen({ recording_id: 'recording-1' })
  expect(viewer.setTimeline).toHaveBeenCalledWith('recording-1', 'episode_time')

  recordingUrl.value = '/api/artifacts/second.rrd'
  await nextTick()
  expect(viewer.stop).toHaveBeenCalledTimes(1)
  expect(viewer.unsubscribe).toHaveBeenCalledTimes(1)
  expect(viewer.start).toHaveBeenCalledTimes(2)

  app.unmount()
  expect(viewer.stop).toHaveBeenCalledTimes(2)
  expect(viewer.unsubscribe).toHaveBeenCalledTimes(2)
  host.remove()
})

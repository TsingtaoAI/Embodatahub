import { createApp, nextTick, reactive } from 'vue'
import DenseAnnotationPanel from '../src/components/quality/DenseAnnotationPanel.vue'
import { translations } from '../src/i18n'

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

async function waitForUpdates() {
  for (let index = 0; index < 15; index += 1) {
    await new Promise((resolve) => setTimeout(resolve, 10))
    await nextTick()
  }
}

function response(body: unknown, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: status === 200 ? 'OK' : 'Error',
    json: async () => body,
  } as Response
}

function timelineBody() {
  return {
    view: 'v1',
    episode_id: 'project-a/ep-0',
    label_version: 'v1',
    artifact_ref: 'artifacts/label-timeline/current.json',
    dense_fields: {
      status: 'recorded',
      statuses: {
        object_states: 'recorded',
        target_frames: 'recorded',
        multimodal_evidence: 'not_recorded',
      },
      objects: [
        {
          object_id: 'cup-1',
          category: 'grasp_target',
          transitions: [
            {
              status: 'confirmed',
              from_state: 'on_table',
              to_state: 'grasped',
              confidence: 0.9,
            },
          ],
          first_target_frame: {
            status: 'recorded',
            frame: 2,
            reason: null,
          },
          final_result_frame: {
            status: 'unavailable',
            frame: null,
            reason: 'final result frame was not captured',
          },
        },
        {
          object_id: 'bottle-1',
          category: 'operated_object',
          transitions: [
            {
              status: 'indeterminate',
              from_state: 'grasped',
              to_state: null,
              indeterminate_reason: 'transition evidence is unresolved',
            },
          ],
          first_target_frame: {
            status: 'unavailable',
            frame: null,
            reason: 'no first target frame is recorded',
          },
          final_result_frame: {
            status: 'unavailable',
            frame: null,
            reason: 'no final result frame is recorded',
          },
        },
      ],
    },
  }
}

function windowsBody(episode = 0) {
  return {
    status: 'recorded',
    episode_index: episode,
    episode_id: `project-a/ep-${episode}`,
    fps: 10,
    frame_count: 30,
    duration_seconds: 3,
    window_seconds: 2,
    overlap_seconds: 0,
    planned_windows: 2,
    stitching: { status: 'available', contiguous: true, gaps: [], overlaps: [] },
    cost_records: { status: 'recorded', total: 0.5 },
    windows: [
      {
        window_id: 'win-0',
        start_frame: 0,
        end_frame: 19,
        frame_count: 20,
        processing: {
          status: 'completed',
          attempt: 1,
          cost: 0.5,
          cost_status: 'recorded',
          reason: null,
        },
      },
      {
        window_id: 'win-1',
        start_frame: 20,
        end_frame: 29,
        frame_count: 10,
        processing: {
          status: 'failed',
          attempt: 2,
          cost: null,
          cost_status: 'not_recorded',
          failure_reason: 'window annotation failed validation',
        },
      },
    ],
  }
}

function subgoalsBody(episode = 0) {
  return {
    status: 'recorded',
    episode_index: episode,
    episode_id: `project-a/ep-${episode}`,
    total_subgoals: 2,
    evaluated_subgoals: 1,
    unevaluated_subgoals: ['place'],
    completion_status_counts: { achieved: 1, partial: 1 },
    aggregate_execution_quality: 0.75,
    aggregate_execution_quality_limitation: 'one subgoal is not evaluated',
    aggregate_completion: null,
    aggregate_completion_limitation: 'completion requires every subgoal result',
    results_status: 'recorded',
    results_reason: null,
    subgoals: [
      {
        name: 'reach',
        completion_status: 'achieved',
        evaluated: true,
        execution_quality_status: 'available',
        execution_quality: 0.75,
        completion: null,
        limitation: 'derived from timeline',
        evaluation_limitation: null,
      },
      {
        name: 'place',
        completion_status: 'not_recorded',
        evaluated: false,
        execution_quality_status: 'not_evaluated',
        execution_quality: null,
        completion: null,
        limitation: '',
        evaluation_limitation: 'no explicit subgoal result is recorded',
      },
    ],
  }
}

test('displays dense object states, missing target frames, window states and subgoal report', async () => {
  const fetchMock = vi.fn().mockImplementation((input: string) => {
    const url = String(input)
    if (url.includes('/label-timeline')) return Promise.resolve(response(timelineBody()))
    if (url.includes('/label-windows')) return Promise.resolve(response(windowsBody()))
    if (url.includes('/subgoal-report')) return Promise.resolve(response(subgoalsBody()))
    return Promise.resolve(response({ detail: 'not found' }, 404))
  })
  vi.stubGlobal('fetch', fetchMock)
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(DenseAnnotationPanel, {
    projectId: 'project-a',
    episodeIndex: 0,
  })
  app.mount(host)
  await waitForUpdates()
  const text = host.textContent ?? ''
  expect(text).toContain('cup-1')
  expect(text).toContain('confirmed: on_table -> grasped')
  expect(text).toContain('indeterminate')
  expect(text).toContain('transition evidence is unresolved')
  expect(text).toContain('unavailable · frame unavailable · final result frame was not captured')
  expect(text).toContain('recorded · frame 2')
  expect(text).toContain('win-0')
  expect(text).toContain('completed')
  expect(text).toContain('failed')
  expect(text).toContain('window annotation failed validation')
  expect(text).toContain('reach')
  expect(text).toContain('place')
  expect(text).toContain('not_evaluated')
  expect(text).toContain('one subgoal is not evaluated')
  expect(text).toContain('object_states: recorded')
  expect(text).toContain('multimodal_evidence: not_recorded')
  expect(fetchMock.mock.calls.every(([, init]) => !init || !init.method || init.method === 'GET')).toBe(true)
  app.unmount()
  host.remove()
  vi.unstubAllGlobals()
})

test('shows empty states when timeline and results are missing and window plan is unavailable', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn().mockImplementation((input: string) => {
      const url = String(input)
      if (url.includes('/label-timeline')) {
        return Promise.resolve(response({ detail: 'no label timeline' }, 404))
      }
      if (url.includes('/label-windows')) {
        return Promise.resolve(
          response({
            status: 'unavailable',
            reason: 'dataset frame rate is unavailable',
            episode_index: 0,
            episode_id: 'project-a/ep-0',
            windows: [],
            stitching: { status: 'unavailable' },
          }),
        )
      }
      if (url.includes('/subgoal-report')) {
        return Promise.resolve(
          response({
            status: 'unavailable',
            reason: 'no label timeline is recorded for this episode',
            episode_index: 0,
            episode_id: 'project-a/ep-0',
            total_subgoals: 0,
            evaluated_subgoals: 0,
            unevaluated_subgoals: [],
            completion_status_counts: {},
            subgoals: [],
            results_status: 'not_evaluated',
            results_reason: 'no subgoal results are recorded',
          }),
        )
      }
      return Promise.resolve(response({ detail: 'not found' }, 404))
    }),
  )
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(DenseAnnotationPanel, {
    projectId: 'project-a',
    episodeIndex: 0,
  })
  app.mount(host)
  await waitForUpdates()
  const text = host.textContent ?? ''
  expect(text).toContain('No label timeline is recorded')
  expect(text).toContain('Window plan unavailable: dataset frame rate is unavailable')
  expect(text).toContain('Subgoal report unavailable: no label timeline is recorded for this episode')
  expect(text).toContain('No window plan is recorded')
  expect(text).toContain('No subgoal is recorded')
  app.unmount()
  host.remove()
  vi.unstubAllGlobals()
})

test('clears previous episode data when switching episode without writing state', async () => {
  const pendingResolvers: Array<(value: Response) => void> = []
  const fetchMock = vi.fn().mockImplementation((input: string) => {
    const url = String(input)
    if (url.includes('/episodes/0/')) {
      if (url.includes('/label-timeline')) return Promise.resolve(response(timelineBody()))
      if (url.includes('/label-windows')) return Promise.resolve(response(windowsBody(0)))
      if (url.includes('/subgoal-report')) return Promise.resolve(response(subgoalsBody(0)))
    }
    if (url.includes('/episodes/1/')) {
      return new Promise<Response>((resolve) => {
        pendingResolvers.push(resolve)
      })
    }
    return Promise.resolve(response({ detail: 'not found' }, 404))
  })
  vi.stubGlobal('fetch', fetchMock)
  const state = reactive({ projectId: 'project-a' as string | null, episodeIndex: 0 as number | null })
  const Host = {
    components: { DenseAnnotationPanel },
    setup: () => ({ state }),
    template: '<DenseAnnotationPanel :project-id="state.projectId" :episode-index="state.episodeIndex" />',
  }
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(Host)
  app.mount(host)
  await waitForUpdates()
  expect(host.textContent).toContain('cup-1')

  state.episodeIndex = 1
  await nextTick()
  expect(host.textContent).not.toContain('cup-1')
  expect(host.textContent).not.toContain('win-0')
  await waitForUpdates()
  expect(pendingResolvers.length).toBeGreaterThanOrEqual(3)
  for (const resolve of pendingResolvers) {
    resolve(response({ detail: 'no label timeline' }, 404))
  }
  await waitForUpdates()
  expect(host.textContent).not.toContain('cup-1')
  expect(host.textContent).toContain('No label timeline is recorded')

  state.projectId = 'project-b'
  await nextTick()
  expect(host.textContent).not.toContain('cup-1')
  expect(fetchMock.mock.calls.every(([, init]) => !init || !init.method || init.method === 'GET')).toBe(true)
  app.unmount()
  host.remove()
  vi.unstubAllGlobals()
})

test('renders Chinese labels and localized reasons when given the Chinese copy', async () => {
  const fetchMock = vi.fn().mockImplementation((input: string) => {
    const url = String(input)
    if (url.includes('/label-timeline')) {
      return Promise.resolve(
        response({
          view: 'v1',
          dense_fields: {
            status: 'recorded',
            statuses: {
              object_states: 'recorded',
              target_frames: 'not_recorded',
              multimodal_evidence: 'not_recorded',
            },
            objects: [],
          },
        }),
      )
    }
    if (url.includes('/label-windows')) {
      return Promise.resolve(
        response({
          status: 'unavailable',
          reason: 'dataset frame rate is unavailable',
        }),
      )
    }
    if (url.includes('/subgoal-report')) {
      return Promise.resolve(
        response({
          status: 'unavailable',
          reason:
            "no label timeline is recorded for this episode: 'no label timeline for project project-a episode 0'",
        }),
      )
    }
    return Promise.resolve(response({ detail: 'not found' }, 404))
  })
  vi.stubGlobal('fetch', fetchMock)
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(DenseAnnotationPanel, {
    projectId: 'project-a',
    episodeIndex: 0,
    copy: translations.zh,
  })
  app.mount(host)
  await waitForUpdates()
  const text = host.textContent ?? ''
  expect(text).toContain('密集标注与长 episode')
  expect(text).toContain('长 episode 窗口规划与处理状态')
  expect(text).toContain('子目标报告')
  expect(text).toContain('窗口规划不可用：数据集帧率不可用')
  expect(text).toContain('子目标报告不可用：当前 episode 尚未记录标注时间线：项目 project-a 的 episode 0 没有标注时间线')
  expect(text).toContain('物体状态: 已记录')
  expect(text).toContain('目标帧: 未记录')
  expect(text).not.toContain('Window plan unavailable')
  expect(text).not.toContain('Subgoal report unavailable')
  expect(text).not.toContain('object_states')
  app.unmount()
  host.remove()
  vi.unstubAllGlobals()
})

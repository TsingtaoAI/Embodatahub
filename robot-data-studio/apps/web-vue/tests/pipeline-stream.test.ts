import { runPipelineStream } from '../src/api'

function streamResponse(chunks: string[]) {
  const encoder = new TextEncoder()
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk))
      controller.close()
    },
  })
  return new Response(stream, { status: 200 })
}

afterEach(() => vi.unstubAllGlobals())

test('parses progress split across chunks and returns the completed run', async () => {
  const progress = vi.fn()
  const response = streamResponse([
    'event: progress\ndata: {"phase":"filters",',
    '"completed":1,"total":2}\n\nevent: done\ndata: ',
    '{"cleaning":{"run_id":"clean"},"filters":{"run_id":"filters"}}\n\n',
  ])
  const fetchMock = vi.fn().mockResolvedValue(response)
  vi.stubGlobal('fetch', fetchMock)
  const result = await runPipelineStream('project', undefined, [2], {
    enabled_filter_stages: ['visual_quality'],
    quality_weights: { visual_quality: 2 },
    execution_weights: { cleanliness: 1.5, steadiness: 1, efficiency: 0.5 },
  }, progress)
  expect(progress).toHaveBeenCalledWith({ phase: 'filters', completed: 1, total: 2 })
  expect(result.cleaning.run_id).toBe('clean')
  const request = JSON.parse(fetchMock.mock.calls[0][1].body)
  expect(request.episode_indexes).toEqual([2])
  expect(request.enabled_filter_stages).toEqual(['visual_quality'])
  expect(request.execution_weights).toEqual({ cleanliness: 1.5, steadiness: 1, efficiency: 0.5 })
  expect(request).not.toHaveProperty('vlm')
})

test('reports an error event instead of silently returning a partial run', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(streamResponse([
    'event: error\ndata: {"message":"pipeline failed"}\n\n',
  ])))
  await expect(runPipelineStream('project', undefined, undefined, undefined, vi.fn()))
    .rejects.toThrow('pipeline failed')
})

test('surfaces budget_paused event without throwing a generic result error', async () => {
  const onBudgetPaused = vi.fn()
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(streamResponse([
    'event: budget_paused\ndata: {"message":"over budget","estimated_cost":12.5,"budget":10}\n\n',
  ])))
  await expect(runPipelineStream('project', undefined, undefined, undefined, vi.fn(), onBudgetPaused))
    .rejects.toMatchObject({ budgetPaused: { estimated_cost: 12.5, budget: 10 } })
  expect(onBudgetPaused).toHaveBeenCalledWith({ message: 'over budget', estimated_cost: 12.5, budget: 10 })
})

test('POSTs an explicit continue-budget request', async () => {
  const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ status: 'continuation_recorded', estimate: 12.5 }) })
  vi.stubGlobal('fetch', fetchMock)
  const { continueBudget } = await import('../src/api')
  const result = await continueBudget('project', 12.5)
  expect(result.estimate).toBe(12.5)
  const body = JSON.parse(fetchMock.mock.calls[0][1].body)
  expect(body).toEqual({ estimate: 12.5 })
  expect(fetchMock.mock.calls[0][1].method).toBe('POST')
})

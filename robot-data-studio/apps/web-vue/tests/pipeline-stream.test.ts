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
    enabled_filter_stages: ['visual_quality'], quality_weights: { visual_quality: 2 },
  }, progress)
  expect(progress).toHaveBeenCalledWith({ phase: 'filters', completed: 1, total: 2 })
  expect(result.cleaning.run_id).toBe('clean')
  const request = JSON.parse(fetchMock.mock.calls[0][1].body)
  expect(request.episode_indexes).toEqual([2])
  expect(request.enabled_filter_stages).toEqual(['visual_quality'])
  expect(request).not.toHaveProperty('vlm')
})

test('reports an error event instead of silently returning a partial run', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(streamResponse([
    'event: error\ndata: {"message":"pipeline failed"}\n\n',
  ])))
  await expect(runPipelineStream('project', undefined, undefined, undefined, vi.fn()))
    .rejects.toThrow('pipeline failed')
})

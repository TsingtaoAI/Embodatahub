import { request } from '../src/api/client'

afterEach(() => {
  vi.unstubAllGlobals()
})

function errorResponse(body: unknown) {
  return { ok: false, statusText: 'Conflict', json: async () => body } as Response
}

test('request renders object details structurally and attaches budget pause metadata', async () => {
  const fetchMock = vi.fn().mockResolvedValue(errorResponse({
    detail: {
      message: 'estimate exceeds budget',
      estimated_cost: 12.5,
      budget: 10,
    },
  }))
  vi.stubGlobal('fetch', fetchMock)

  await expect(request('/api/projects/project/cleaning/runs')).rejects.toMatchObject({
    message: 'estimate exceeds budget',
    budgetPaused: {
      message: 'estimate exceeds budget',
      estimated_cost: 12.5,
      budget: 10,
    },
  })
})

test('request stringifies unstructured object details instead of showing [object Object]', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(errorResponse({
    detail: { code: 'blocked', reason: 'dataset locked' },
  })))

  await expect(request('/api/projects/project/filters/runs')).rejects.toMatchObject({
    message: '{"code":"blocked","reason":"dataset locked"}',
  })
  await expect(request('/api/projects/project/filters/runs')).rejects.not.toThrow('[object Object]')
})

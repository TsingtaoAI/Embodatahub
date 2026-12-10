import { listFormats } from '../src/api'
import { useLanguage } from '../src/composables/useLanguage'

test('switches language and persists the preference', () => {
  const values = new Map<string, string>()
  Object.defineProperty(window, 'localStorage', {
    configurable: true,
    value: {
      getItem: (key: string) => values.get(key) ?? null,
      setItem: (key: string, value: string) => values.set(key, value),
    },
  })
  const { language, copy, setLanguage } = useLanguage()
  setLanguage('en')
  expect(language.value).toBe('en')
  expect(copy.value.topbar.qualityInspection).toBe('Dataset QC')
  expect(window.localStorage.getItem('robot-data-studio-language')).toBe('en')
})

test('requests formats and refreshes a rejected session once', async () => {
  const fetchMock = vi
    .fn()
    .mockResolvedValueOnce(new Response('', { status: 401 }))
    .mockResolvedValueOnce(new Response('', { status: 200 }))
    .mockResolvedValueOnce(
      new Response('[]', { status: 200, headers: { 'Content-Type': 'application/json' } }),
    )
  vi.stubGlobal('fetch', fetchMock)
  expect(await listFormats()).toEqual([])
  expect(fetchMock.mock.calls[1][0]).toBe('/auth/refresh-token')
  expect(fetchMock.mock.calls[2][0]).toBe(fetchMock.mock.calls[0][0])
  vi.unstubAllGlobals()
})

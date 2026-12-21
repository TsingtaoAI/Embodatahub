import { createApp, nextTick } from 'vue'
import GovernancePanels from '../src/components/quality/GovernancePanels.vue'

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
  for (let index = 0; index < 18; index += 1) {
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

function findButton(root: ParentNode, label: string): HTMLButtonElement | undefined {
  return [...root.querySelectorAll('button')].find(
    (button) => button.textContent?.trim() === label,
  ) as HTMLButtonElement | undefined
}

function openModal(): HTMLElement | null {
  const wraps = [...document.querySelectorAll('.ant-modal-wrap')] as HTMLElement[]
  const visible = wraps.find((wrap) => wrap.style.display !== 'none')
  return visible?.querySelector('.ant-modal') ?? null
}

function setInput(
  root: ParentNode,
  label: string,
  value: string,
  selector = 'input',
) {
  const input = root.querySelector(`${selector}[aria-label="${label}"]`) as
    | HTMLInputElement
    | HTMLTextAreaElement
  expect(input, `control ${label}`).toBeTruthy()
  input.value = value
  input.dispatchEvent(new Event('input', { bubbles: true }))
}

async function switchSection(host: HTMLElement, label: string) {
  const item = [...host.querySelectorAll('.ant-segmented-item, [role="radio"]')].find(
    (element) => element.textContent?.trim() === label,
  )
  expect(item, `section ${label}`).toBeTruthy()
  ;(item as HTMLElement).click()
  await waitForUpdates()
}

test('views, edits, validates, rolls back and preserves gate config on server failure', async () => {
  let currentVersion = 'v1'
  const history: Array<Record<string, unknown>> = [
    {
      version: 'v1',
      thresholds: { subgoal_agreement: 0.9 },
      review_types: ['human_review'],
    },
  ]
  const audits: Array<Record<string, unknown>> = [
    {
      action: 'gate_config_update',
      confirmation_action: 'gate_config_update',
      target: 'project-a/model-governance/gate-config',
      actor: 'initial-admin',
      at: '2026-01-01T00:00:00Z',
      reason: 'initial version',
      accepted_estimate: null,
      before: null,
      after: { version: 'v1' },
    },
  ]
  const postCalls: Array<{ url: string; body: Record<string, any> }> = []
  let rollbackShouldFail = false

  const fetchMock = vi.fn().mockImplementation((input: string, init?: RequestInit) => {
    const url = String(input)
    const method = init?.method ?? 'GET'
    if (url.includes('/model-governance/runs')) {
      return Promise.resolve(response({ status: 'not_recorded', runs: [], count: 0 }))
    }
    if (url.includes('/model-governance/models')) {
      return Promise.resolve(response({ status: 'not_recorded', models: {}, audits: [] }))
    }
    if (url.includes('/model-governance/gate-config/versions') && method === 'POST') {
      const body = JSON.parse(String(init?.body))
      postCalls.push({ url, body })
      currentVersion = body.version
      history.push({
        version: body.version,
        thresholds: body.thresholds,
        review_types: body.review_types,
      })
      audits.push({
        action: 'gate_config_update',
        confirmation_action: body.confirmation.action,
        target: body.confirmation.target,
        actor: 'server-admin',
        at: '2026-01-02T00:00:00Z',
        reason: body.reason,
        accepted_estimate: null,
        before: { version: 'v1' },
        after: { version: body.version },
      })
      return Promise.resolve(
        response({
          status: 'recorded',
          version: body.version,
          current: { ...history[history.length - 1] },
          history,
          audits,
          confirmation_target: 'project-a/model-governance/gate-config',
        }),
      )
    }
    if (url.includes('/model-governance/gate-config/rollback') && method === 'POST') {
      const body = JSON.parse(String(init?.body))
      postCalls.push({ url, body })
      if (rollbackShouldFail) {
        return Promise.resolve(
          response(
            {
              detail: {
                error: 'validation_error',
                message: 'rollback version is not retained',
                field: 'version',
              },
            },
            422,
          ),
        )
      }
      currentVersion = body.version
      audits.push({
        action: 'gate_config_rollback',
        confirmation_action: body.confirmation.action,
        target: body.confirmation.target,
        actor: 'server-admin',
        at: '2026-01-03T00:00:00Z',
        reason: body.reason,
        accepted_estimate: null,
        before: { version: 'v2' },
        after: { version: body.version },
      })
      return Promise.resolve(
        response({
          status: 'recorded',
          version: body.version,
          current: history.find((item) => item.version === body.version),
          history,
          audits,
          confirmation_target: 'project-a/model-governance/gate-config',
        }),
      )
    }
    if (url.includes('/model-governance/gate-config')) {
      return Promise.resolve(
        response({
          status: 'recorded',
          version: currentVersion,
          current: history.find((item) => item.version === currentVersion),
          history,
          audits,
          confirmation_target: 'project-a/model-governance/gate-config',
        }),
      )
    }
    return Promise.resolve(response({ detail: 'not found' }, 404))
  })
  vi.stubGlobal('fetch', fetchMock)

  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(GovernancePanels, {
    projectId: 'project-a',
    episodeIndex: 0,
  })
  app.mount(host)
  await waitForUpdates()
  await switchSection(host, 'Model lifecycle')

  const configPanel = host.querySelector('.gate-config-panel')!
  expect(configPanel.textContent).toContain('v1')
  expect(configPanel.textContent).toContain('subgoal_agreement')
  expect(configPanel.textContent).toContain('human_review')
  const actionCard = host.querySelector('.governance-actions-card')!

  setInput(actionCard, 'Action reason', 'raise gate threshold')
  setInput(actionCard, 'Gate config version', 'v2')
  setInput(actionCard, 'Gate config thresholds', 'not-json', 'textarea')
  setInput(actionCard, 'Gate config review types', 'human_review, expert')

  findButton(actionCard, 'Save gate config')!.click()
  await waitForUpdates()
  expect(actionCard.textContent).toContain('thresholds must be valid JSON')
  expect(document.body.textContent).not.toContain('Confirm gate_config_update')
  expect(postCalls).toHaveLength(0)

  setInput(actionCard, 'Gate config thresholds', '{"subgoal_agreement": 0.85}', 'textarea')
  findButton(actionCard, 'Save gate config')!.click()
  await waitForUpdates()
  const modal = openModal()!
  expect(modal).toBeTruthy()
  const modalText = modal.textContent ?? ''
  expect(modalText).toContain('gate_config_update')
  expect(modalText).toContain('project-a/model-governance/gate-config')
  expect(modalText).toContain('Current gate configuration v1 is replaced by version v2')
  findButton(modal, 'Cancel')!.click()
  await waitForUpdates()
  expect(openModal()).toBeNull()
  expect(postCalls).toHaveLength(0)

  findButton(actionCard, 'Save gate config')!.click()
  await waitForUpdates()
  findButton(openModal()!, 'Confirm')!.click()
  await waitForUpdates()
  expect(postCalls).toHaveLength(1)
  const updateCall = postCalls[0]
  expect(updateCall.url).toContain('/model-governance/gate-config/versions')
  expect(updateCall.body).toMatchObject({
    reason: 'raise gate threshold',
    version: 'v2',
    thresholds: { subgoal_agreement: 0.85 },
    review_types: ['human_review', 'expert'],
    confirmation: {
      action: 'gate_config_update',
      target: 'project-a/model-governance/gate-config',
      acknowledged: true,
    },
  })
  expect(host.querySelector('.gate-config-panel')!.textContent).toContain('Current versionv2')
  expect(host.querySelector('.governance-audits')?.textContent).toContain('server-admin')
  const getCallsAfterUpdate = fetchMock.mock.calls.filter(
    ([input, init]) =>
      String(input).includes('/model-governance/gate-config') &&
      (!init || !init.method || init.method === 'GET'),
  )
  expect(getCallsAfterUpdate.length).toBeGreaterThanOrEqual(2)

  setInput(actionCard, 'Action reason', 'rollback broken version')
  setInput(actionCard, 'Rollback gate config version', 'v1')
  findButton(actionCard, 'Rollback gate config')!.click()
  await waitForUpdates()
  const rollbackModal = openModal()!
  expect(rollbackModal.textContent).toContain('gate_config_rollback')
  expect(rollbackModal.textContent).toContain('returns to the selected historical version')
  findButton(rollbackModal, 'Confirm')!.click()
  await waitForUpdates()
  expect(postCalls).toHaveLength(2)
  expect(postCalls[1].body).toMatchObject({
    reason: 'rollback broken version',
    version: 'v1',
    confirmation: {
      action: 'gate_config_rollback',
      target: 'project-a/model-governance/gate-config',
      acknowledged: true,
    },
  })
  expect(host.querySelector('.gate-config-panel')!.textContent).toContain(
    'Current versionv1',
  )
  expect(host.querySelector('.governance-audits')?.textContent).toContain(
    'gate_config_rollback',
  )

  rollbackShouldFail = true
  setInput(actionCard, 'Action reason', 'rollback unavailable version')
  setInput(actionCard, 'Rollback gate config version', 'v0')
  findButton(actionCard, 'Rollback gate config')!.click()
  await waitForUpdates()
  findButton(openModal()!, 'Confirm')!.click()
  await waitForUpdates()
  const failedModal = openModal()!
  expect(failedModal).toBeTruthy()
  expect(failedModal.textContent).toContain('rollback version is not retained')
  const configAfterFailure = host.querySelector('.gate-config-panel')!.textContent ?? ''
  expect(configAfterFailure).toContain('Current versionv1')
  expect(configAfterFailure).toContain('v2')
  expect(configAfterFailure).not.toContain('Current versionv0')
  findButton(failedModal, 'Cancel')!.click()
  await waitForUpdates()

  app.unmount()
  host.remove()
  vi.unstubAllGlobals()
}, 30000)

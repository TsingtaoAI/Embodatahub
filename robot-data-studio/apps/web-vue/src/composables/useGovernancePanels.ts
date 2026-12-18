import { computed, ref, watch, type ComputedRef, type Ref } from 'vue'

export type PanelStatus =
  | 'recorded'
  | 'not_recorded'
  | 'unavailable'
  | 'blocked'
  | 'pending'
  | 'indeterminate'

export type GovernanceSection =
  | 'golden'
  | 'model'
  | 'batch'
  | 'review'
  | 'delivery'
  | 'multimodal'

export const GOVERNANCE_SECTIONS: GovernanceSection[] = [
  'golden',
  'model',
  'batch',
  'review',
  'delivery',
  'multimodal',
]

export interface PanelRow {
  key: string
  label: string
  value: string
  status: PanelStatus
  reason?: string
  evidenceRefs?: string[]
}

export interface GovernanceSnapshot {
  golden?: {
    corpusId?: string | null
    version?: string | null
    frozen?: boolean
    metric?: string | null
    status?: string | null
    fidelity?: string | null
    dictionary?: string | null
    report?: string | null
  }
  model?: {
    kind?: string | null
    model?: string | null
    version?: string | null
    gate?: string | null
    comparison?: string | null
    diff?: string | null
    rerun?: string | null
  }
  batch?: {
    state?: string | null
    estimate?: number | null
    gpu?: string | null
    reason?: string | null
  }
  review?: {
    arbitration?: string | null
    queue?: string | null
    sampling?: string | null
    reason?: string | null
  }
  delivery?: {
    dashboard?: string | null
    dataCard?: string | null
    selfCheck?: string | null
    grade?: string | null
    gradingBasis?: string | null
    package?: string | null
    reason?: string | null
  }
  multimodal?: {
    adapter?: string | null
    thresholds?: string | null
    alignment?: string | null
    decision?: string | null
    reason?: string | null
  }
}

export type ConfirmationAction =
  | 'resume'
  | 'cancel'
  | 'publish'
  | 'rollback'
  | 'authorization_change'
  | 'package_assembly'

export interface ConfirmationRequest {
  action: ConfirmationAction
  target: string
  summary: string
  acceptedEstimate?: number | null
}

export interface GovernanceAuditEntry {
  action: ConfirmationAction
  target: string
  actor: string
  at: string
  summary: string
  acceptedEstimate?: number | null
}

const UNAVAILABLE = 'unavailable'
const NOT_RECORDED = 'not_recorded'

function display(value: string | null | undefined): string {
  return typeof value === 'string' && value.trim() ? value : UNAVAILABLE
}

function row(
  key: string,
  label: string,
  value: string | null | undefined,
  status: PanelStatus = 'recorded',
  reason?: string | null,
): PanelRow {
  return {
    key,
    label,
    value: display(value),
    status: reason && value ? status : value ? status : 'unavailable',
    reason: reason ?? undefined,
  }
}

function normaliseStatus(value: string | null | undefined): PanelStatus {
  const allowed: PanelStatus[] = [
    'recorded',
    'not_recorded',
    'unavailable',
    'blocked',
    'pending',
    'indeterminate',
  ]
  return allowed.includes(value as PanelStatus) ? (value as PanelStatus) : 'unavailable'
}

export function buildPanelRows(
  section: GovernanceSection,
  snapshot: GovernanceSnapshot,
): PanelRow[] {
  if (section === 'golden') {
    const data = snapshot.golden ?? {}
    return [
      row('corpus', 'Golden corpus', data.corpusId ? `${display(data.corpusId)}@${display(data.version)}` : null),
      row('frozen', 'Frozen', data.frozen ? 'yes' : NOT_RECORDED, data.frozen ? 'recorded' : 'unavailable'),
      row('metric', 'Metric status', data.metric, normaliseStatus(data.status)),
      row('fidelity', 'Fidelity', data.fidelity, normaliseStatus(data.fidelity)),
      row('dictionary', 'Field dictionary', data.dictionary),
      row('report', 'Report', data.report),
    ]
  }
  if (section === 'model') {
    const data = snapshot.model ?? {}
    const deterministic = data.kind === 'deterministic'
    return [
      row('model', 'Model', deterministic ? NOT_RECORDED : data.model),
      row('version', 'Version', deterministic ? NOT_RECORDED : data.version),
      row('kind', 'Producer kind', data.kind ?? UNAVAILABLE),
      row('gate', 'Golden gate', data.gate, normaliseStatus(data.gate)),
      row('comparison', 'Same-batch comparison', data.comparison, normaliseStatus(data.comparison)),
      row('diff', 'Version diff', data.diff, normaliseStatus(data.diff)),
      row('rerun', 'Recorded-version rerun', data.rerun, normaliseStatus(data.rerun)),
    ]
  }
  if (section === 'batch') {
    const data = snapshot.batch ?? {}
    return [
      row('state', 'Batch state', data.state, normaliseStatus(data.state), data.reason),
      row('estimate', 'Accepted estimate', data.estimate === null || data.estimate === undefined ? null : String(data.estimate)),
      row('gpu', 'GPU admission', data.gpu, normaliseStatus(data.gpu), data.reason),
    ]
  }
  if (section === 'review') {
    const data = snapshot.review ?? {}
    return [
      row('arbitration', 'Arbitration', data.arbitration, normaliseStatus(data.arbitration), data.reason),
      row('queue', 'Manual review queue', data.queue, normaliseStatus(data.queue)),
      row('sampling', 'Sampling report', data.sampling, normaliseStatus(data.sampling), data.reason),
    ]
  }
  if (section === 'delivery') {
    const data = snapshot.delivery ?? {}
    return [
      row('dashboard', 'Audit dashboard', data.dashboard, normaliseStatus(data.dashboard)),
      row('card', 'Data card', data.dataCard, normaliseStatus(data.dataCard)),
      row('selfCheck', 'Eight-dimension self-check', data.selfCheck, normaliseStatus(data.selfCheck)),
      row('grade', 'Graded authorization', data.grade, normaliseStatus(data.grade)),
      row('basis', 'Grading basis', data.gradingBasis, normaliseStatus(data.gradingBasis)),
      row('package', 'Delivery package', data.package, normaliseStatus(data.package), data.reason),
    ]
  }
  return (() => {
    const data = snapshot.multimodal ?? {}
    return [
      row('adapter', 'v2 truth adapter', data.adapter, normaliseStatus(data.adapter), data.reason),
      row('thresholds', 'Alignment thresholds', data.thresholds, normaliseStatus(data.thresholds), data.reason),
      row('alignment', 'Alignment state', data.alignment, normaliseStatus(data.alignment), data.reason),
      row('decision', 'Contact/slip decision', data.decision, normaliseStatus(data.decision), data.reason),
    ]
  })()
}

export function useGovernancePanels(
  projectId: Ref<string | null> | ComputedRef<string | null>,
  episodeIndex: Ref<number | null> | ComputedRef<number | null>,
) {
  const snapshot = ref<GovernanceSnapshot>({})
  const activeSection = ref<GovernanceSection>('golden')
  const pendingConfirmation = ref<ConfirmationRequest | null>(null)
  const audits = ref<GovernanceAuditEntry[]>([])
  const failedAction = ref<string | null>(null)

  const rows: ComputedRef<Record<GovernanceSection, PanelRow[]>> = computed(() => {
    const result = {} as Record<GovernanceSection, PanelRow[]>
    for (const section of GOVERNANCE_SECTIONS) {
      result[section] = buildPanelRows(section, snapshot.value)
    }
    return result
  })

  function setSnapshot(next: GovernanceSnapshot): void {
    snapshot.value = next
  }

  function requestConfirmation(request: ConfirmationRequest): boolean {
    if (pendingConfirmation.value !== null) return false
    pendingConfirmation.value = { ...request }
    failedAction.value = null
    return true
  }

  function cancelConfirmation(): void {
    pendingConfirmation.value = null
  }

  function confirm(actor: string, at: string): GovernanceAuditEntry | null {
    const request = pendingConfirmation.value
    if (!request) return null
    const entry: GovernanceAuditEntry = {
      action: request.action,
      target: request.target,
      actor,
      at,
      summary: request.summary,
      acceptedEstimate: request.acceptedEstimate ?? null,
    }
    audits.value = [...audits.value, entry]
    pendingConfirmation.value = null
    failedAction.value = null
    return entry
  }

  function recordFailure(action: string, reason: string): void {
    failedAction.value = `${action}: ${reason}`
  }

  function reset(): void {
    snapshot.value = {}
    activeSection.value = 'golden'
    pendingConfirmation.value = null
    audits.value = []
    failedAction.value = null
  }

  watch([projectId, episodeIndex], () => { reset(); })

  return {
    snapshot,
    activeSection,
    pendingConfirmation,
    audits,
    failedAction,
    rows,
    setSnapshot,
    requestConfirmation,
    cancelConfirmation,
    confirm,
    recordFailure,
    reset,
  }
}

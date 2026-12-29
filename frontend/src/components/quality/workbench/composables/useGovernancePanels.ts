import {
    computed,
    reactive,
    ref,
    toValue,
    watch,
    type ComputedRef,
    type MaybeRefOrGetter,
    type Ref,
} from 'vue';
import {
    getArbitration,
    getDeliveryAuditDashboard,
    getDeliveryAuthorization,
    getDeliveryDataCard,
    getDeliveryGradingBasis,
    getDeliveryPackage,
    getDeliverySelfCheck,
    getGateConfig,
    getGoldenStatus,
    getModelRuns,
    getModels,
    getMultimodalEvidence,
    getSamplingConfig,
    getSamplingReport,
    listBatchJobs,
    listReviewQueue,
} from '../api/governance';
import type { GovernanceAuditRecord } from '../api/governance/types';
import { translations, type Translation } from '../i18n';
import {
    governanceCopy,
    localizeGovernanceMetric,
    localizeGovernanceReason,
    localizeGovernanceToken,
    type GovernanceCopy,
} from '../i18n/governance';

export type PanelStatus =
    | 'recorded'
    | 'not_recorded'
    | 'unavailable'
    | 'blocked'
    | 'pending'
    | 'indeterminate';

export type GovernanceSection =
    | 'golden'
    | 'model'
    | 'batch'
    | 'review'
    | 'delivery'
    | 'multimodal';

export const GOVERNANCE_SECTIONS: GovernanceSection[] = [
    'golden',
    'model',
    'batch',
    'review',
    'delivery',
    'multimodal',
];

export interface PanelRow {
    key: string;
    label: string;
    value: string;
    status: PanelStatus;
    reason?: string;
    evidenceRefs?: string[];
}

export interface GovernanceSnapshot {
    golden?: {
        corpusId?: string | null;
        version?: string | null;
        frozen?: boolean;
        metric?: string | null;
        status?: string | null;
        fidelity?: string | null;
        dictionary?: string | null;
        report?: string | null;
        reason?: string | null;
    };
    model?: {
        kind?: string | null;
        model?: string | null;
        version?: string | null;
        gate?: string | null;
        comparison?: string | null;
        diff?: string | null;
        rerun?: string | null;
        reason?: string | null;
    };
    batch?: {
        state?: string | null;
        estimate?: number | null;
        gpu?: string | null;
        reason?: string | null;
    };
    review?: {
        arbitration?: string | null;
        queue?: string | null;
        sampling?: string | null;
        samplingStatus?: string | null;
        reason?: string | null;
    };
    delivery?: {
        dashboard?: string | null;
        dataCard?: string | null;
        selfCheck?: string | null;
        grade?: string | null;
        gradingBasis?: string | null;
        package?: string | null;
        reason?: string | null;
    };
    multimodal?: {
        adapter?: string | null;
        thresholds?: string | null;
        alignment?: string | null;
        decision?: string | null;
        reason?: string | null;
    };
}

export type ConfirmationAction =
    | 'resume'
    | 'cancel'
    | 'publish'
    | 'rollback'
    | 'authorization_change'
    | 'package_assembly'
    | 'resume_batch_job'
    | 'continue_batch_job'
    | 'cancel_batch_job'
    | 'create_batch_job'
    | 'open_arbitration'
    | 'conclude_arbitration'
    | 'create_review_queue_item'
    | 'transition_review_queue_item'
    | 'create_sampling_version'
    | 'rollback_sampling_config'
    | 'rerun_model_version'
    | 'run_multi_model_batch'
    | 'register_model_version'
    | 'deprecate_model_version'
    | 'rollback_model_version'
    | 'evaluate_regression_gate'
    | 'gate_config_update'
    | 'gate_config_rollback'
    | 'change_delivery_authorization'
    | 'assemble_delivery_package';

export interface ConfirmationRequest {
    action: string;
    target: string;
    summary: string;
    reason?: string;
    impact?: string;
    acceptedEstimate?: number | null;
    refresh?: GovernanceSection[];
    execute: () => Promise<unknown>;
}

export interface GovernanceAuditEntry {
    auditKey?: string;
    action: string;
    confirmationAction?: string;
    target: string;
    actor: string;
    at: string;
    reason: string;
    summary?: string;
    acceptedEstimate?: number | null;
    section?: GovernanceSection;
    details?: Record<string, unknown>;
}

export interface SectionState {
    status: 'idle' | 'loading' | 'ready' | 'error';
    snapshot: Record<string, unknown>;
    data: Record<string, unknown> | null;
    error: string | null;
}

const UNAVAILABLE = 'unavailable';
const NOT_RECORDED = 'not_recorded';

function display(value: string | null | undefined): string {
    return typeof value === 'string' && value.trim() ? value : UNAVAILABLE;
}

function row(
    g: GovernanceCopy,
    key: string,
    label: string,
    value: string | null | undefined,
    status?: PanelStatus,
    reason?: string | null,
): PanelRow {
    const raw = display(value);
    return {
        key,
        label,
        value: localizeGovernanceToken(g, raw),
        status:
            raw === UNAVAILABLE && !status
                ? 'unavailable'
                : (status ?? 'recorded'),
        ...(reason ? { reason: localizeGovernanceReason(g, reason) } : {}),
    };
}

function normaliseStatus(value: string | null | undefined): PanelStatus {
    const allowed: PanelStatus[] = [
        'recorded',
        'not_recorded',
        'unavailable',
        'blocked',
        'pending',
        'indeterminate',
    ];
    if (!value) return 'unavailable';
    if (allowed.includes(value as PanelStatus)) return value as PanelStatus;
    const mapped: Record<string, PanelStatus> = {
        unrecorded: 'not_recorded',
        unverified: 'blocked',
        insufficient: 'blocked',
        evaluated_empty: 'not_recorded',
        available: 'recorded',
        ready: 'recorded',
        assembled: 'recorded',
        consistent: 'recorded',
        success: 'recorded',
        completed: 'recorded',
        pass: 'recorded',
        running: 'pending',
        queued: 'pending',
        in_review: 'pending',
        waiting_gpu: 'blocked',
        paused: 'blocked',
        failed: 'blocked',
        inconsistent: 'blocked',
        rejected: 'blocked',
    };
    return mapped[value] ?? 'unavailable';
}

function text(value: unknown, fallback = UNAVAILABLE): string {
    return typeof value === 'string' && value.trim() ? value : fallback;
}

export function buildPanelRows(
    section: GovernanceSection,
    snapshot: GovernanceSnapshot,
    g: GovernanceCopy = governanceCopy.en,
): PanelRow[] {
    if (section === 'golden') {
        const data = snapshot.golden ?? {};
        const reason = data.reason ?? null;
        const corpus =
            data.corpusId && data.version
                ? `${data.corpusId}@${data.version}`
                : null;
        const status = normaliseStatus(data.status);
        return [
            row(
                g,
                'corpus',
                g.rows.goldenCorpus,
                corpus,
                corpus ? 'recorded' : 'unavailable',
                corpus ? null : reason,
            ),
            row(
                g,
                'frozen',
                g.rows.frozen,
                typeof data.frozen === 'boolean'
                    ? data.frozen
                        ? 'yes'
                        : 'no'
                    : null,
                typeof data.frozen === 'boolean'
                    ? data.frozen
                        ? 'recorded'
                        : 'not_recorded'
                    : 'unavailable',
                typeof data.frozen === 'boolean' ? null : reason,
            ),
            row(
                g,
                'metric',
                g.rows.metricStatus,
                data.metric,
                data.metric ? status : 'unavailable',
                reason,
            ),
            row(
                g,
                'fidelity',
                g.rows.fidelity,
                data.fidelity,
                data.fidelity ? normaliseStatus(data.fidelity) : 'unavailable',
                reason,
            ),
            row(
                g,
                'dictionary',
                g.rows.fieldDictionary,
                data.dictionary,
                data.dictionary ? 'recorded' : 'unavailable',
                reason,
            ),
            row(
                g,
                'report',
                g.rows.report,
                data.report,
                data.report ? 'recorded' : 'unavailable',
                reason,
            ),
        ];
    }
    if (section === 'model') {
        const data = snapshot.model ?? {};
        const deterministic = data.kind === 'deterministic';
        const reason = data.reason ?? null;
        const model = deterministic ? 'not_applicable' : data.model;
        const version = deterministic ? 'not_applicable' : data.version;
        return [
            row(
                g,
                'model',
                g.rows.model,
                model,
                deterministic
                    ? 'not_recorded'
                    : model
                      ? 'recorded'
                      : 'unavailable',
                model ? null : reason,
            ),
            row(
                g,
                'version',
                g.rows.version,
                version,
                deterministic
                    ? 'not_recorded'
                    : version
                      ? 'recorded'
                      : 'unavailable',
                version ? null : reason,
            ),
            row(
                g,
                'kind',
                g.rows.producerKind,
                data.kind,
                data.kind ? 'recorded' : 'unavailable',
                reason,
            ),
            row(
                g,
                'gate',
                g.rows.goldenGate,
                data.gate,
                data.gate ? normaliseStatus(data.gate) : 'unavailable',
                reason,
            ),
            row(
                g,
                'comparison',
                g.rows.comparison,
                data.comparison,
                data.comparison
                    ? normaliseStatus(data.comparison)
                    : 'unavailable',
                reason,
            ),
            row(
                g,
                'diff',
                g.rows.diff,
                data.diff,
                data.diff ? normaliseStatus(data.diff) : 'unavailable',
                reason,
            ),
            row(
                g,
                'rerun',
                g.rows.rerun,
                data.rerun,
                data.rerun ? normaliseStatus(data.rerun) : 'unavailable',
                reason,
            ),
        ];
    }
    if (section === 'batch') {
        const data = snapshot.batch ?? {};
        const reason = data.reason ?? null;
        return [
            row(
                g,
                'state',
                g.rows.batchState,
                data.state,
                data.state ? normaliseStatus(data.state) : 'unavailable',
                reason,
            ),
            row(
                g,
                'estimate',
                g.rows.acceptedEstimate,
                data.estimate === null || data.estimate === undefined
                    ? null
                    : String(data.estimate),
                data.estimate === null || data.estimate === undefined
                    ? 'not_recorded'
                    : 'recorded',
                reason,
            ),
            row(
                g,
                'gpu',
                g.rows.gpu,
                data.gpu,
                data.gpu ? normaliseStatus(data.gpu) : 'unavailable',
                reason,
            ),
        ];
    }
    if (section === 'review') {
        const data = snapshot.review ?? {};
        const reason = data.reason ?? null;
        return [
            row(
                g,
                'arbitration',
                g.rows.arbitration,
                data.arbitration,
                data.arbitration
                    ? normaliseStatus(data.arbitration)
                    : 'unavailable',
                reason,
            ),
            row(
                g,
                'queue',
                g.rows.queue,
                data.queue,
                data.queue ? normaliseStatus(data.queue) : 'unavailable',
                reason,
            ),
            row(
                g,
                'sampling',
                g.rows.sampling,
                data.sampling,
                data.sampling
                    ? normaliseStatus(data.samplingStatus ?? data.sampling)
                    : 'unavailable',
                reason,
            ),
        ];
    }
    if (section === 'delivery') {
        const data = snapshot.delivery ?? {};
        const reason = data.reason ?? null;
        return [
            row(
                g,
                'dashboard',
                g.rows.dashboard,
                data.dashboard,
                data.dashboard
                    ? normaliseStatus(data.dashboard)
                    : 'unavailable',
                reason,
            ),
            row(
                g,
                'card',
                g.rows.card,
                data.dataCard,
                data.dataCard ? normaliseStatus(data.dataCard) : 'unavailable',
                reason,
            ),
            row(
                g,
                'selfCheck',
                g.rows.selfCheck,
                data.selfCheck,
                data.selfCheck
                    ? normaliseStatus(data.selfCheck)
                    : 'unavailable',
                reason,
            ),
            row(
                g,
                'grade',
                g.rows.grade,
                data.grade,
                data.grade ? normaliseStatus(data.grade) : 'unavailable',
                reason,
            ),
            row(
                g,
                'basis',
                g.rows.basis,
                data.gradingBasis,
                data.gradingBasis
                    ? normaliseStatus(data.gradingBasis)
                    : 'unavailable',
                reason,
            ),
            row(
                g,
                'package',
                g.rows.package,
                data.package,
                data.package ? normaliseStatus(data.package) : 'unavailable',
                reason,
            ),
        ];
    }
    const data = snapshot.multimodal ?? {};
    const reason = data.reason ?? null;
    return [
        row(
            g,
            'adapter',
            g.rows.adapter,
            data.adapter,
            data.adapter ? normaliseStatus(data.adapter) : 'unavailable',
            reason,
        ),
        row(
            g,
            'thresholds',
            g.rows.thresholds,
            data.thresholds,
            data.thresholds ? normaliseStatus(data.thresholds) : 'unavailable',
            reason,
        ),
        row(
            g,
            'alignment',
            g.rows.alignment,
            data.alignment,
            data.alignment ? normaliseStatus(data.alignment) : 'unavailable',
            reason,
        ),
        row(
            g,
            'decision',
            g.rows.decision,
            data.decision,
            data.decision ? normaliseStatus(data.decision) : 'unavailable',
            reason,
        ),
    ];
}

function asRecord(value: unknown): Record<string, unknown> | null {
    return value !== null && typeof value === 'object' && !Array.isArray(value)
        ? (value as Record<string, unknown>)
        : null;
}

function failureMessage(
    error: unknown,
    g: GovernanceCopy = governanceCopy.en,
): string {
    if (error instanceof Error && error.message) return error.message;
    if (typeof error === 'string' && error.trim()) return error;
    return g.generated.requestFailed;
}

function isAbortError(error: unknown): boolean {
    return (
        (error instanceof DOMException && error.name === 'AbortError') ||
        (error instanceof Error && error.name === 'AbortError')
    );
}

function snapshotGolden(
    data: Record<string, unknown> | null,
    g: GovernanceCopy,
): GovernanceSnapshot {
    const golden = asRecord(data?.golden);
    if (!golden) return { golden: { reason: g.generated.goldenMissing } };
    const metrics = Array.isArray(golden.metrics)
        ? golden.metrics.filter(
              (item): item is Record<string, unknown> =>
                  asRecord(item) !== null,
          )
        : [];
    const fidelity = asRecord(golden.fidelity);
    const metricText =
        metrics.length > 0
            ? metrics
                  .map((item) => {
                      const name = localizeGovernanceMetric(
                          g,
                          text(item.metric, 'metric'),
                      );
                      const value =
                          item.value === null || item.value === undefined
                              ? localizeGovernanceToken(g, UNAVAILABLE)
                              : localizeGovernanceToken(g, String(item.value));
                      const status = localizeGovernanceToken(
                          g,
                          text(item.status, UNAVAILABLE),
                      );
                      return `${name}: ${value} (${status})`;
                  })
                  .join('; ')
            : null;
    return {
        golden: {
            corpusId:
                typeof golden.corpus_id === 'string' ? golden.corpus_id : null,
            version: typeof golden.version === 'string' ? golden.version : null,
            ...(typeof golden.frozen === 'boolean'
                ? { frozen: golden.frozen }
                : {}),
            metric: metricText,
            status: text(golden.status, UNAVAILABLE),
            fidelity: fidelity ? text(fidelity.status, NOT_RECORDED) : null,
            dictionary:
                typeof golden.dictionary_version === 'string'
                    ? golden.dictionary_version
                    : null,
            report:
                golden.report_available === true
                    ? text(golden.report_status, 'recorded')
                    : null,
            reason:
                typeof golden.reason === 'string' && golden.reason
                    ? golden.reason
                    : null,
        },
    };
}

function snapshotModel(
    data: Record<string, unknown> | null,
    _g: GovernanceCopy,
): GovernanceSnapshot {
    const runsResponse = asRecord(data?.runs);
    const gateConfig = asRecord(data?.gateConfig);
    const runs = Array.isArray(runsResponse?.runs)
        ? runsResponse.runs.filter(
              (item): item is Record<string, unknown> =>
                  asRecord(item) !== null,
          )
        : [];
    const latest = runs[0];
    const binding = asRecord(latest?.binding) ?? {};
    const kind = typeof binding.kind === 'string' ? binding.kind : null;
    const model = typeof binding.model === 'string' ? binding.model : null;
    const version =
        typeof binding.model_version === 'string'
            ? binding.model_version
            : typeof latest?.version_fingerprint === 'string'
              ? latest.version_fingerprint
              : null;
    const current = asRecord(gateConfig?.current);
    const gateReason =
        (typeof runsResponse?.reason === 'string' && runsResponse.reason) ||
        (typeof gateConfig?.reason === 'string' && gateConfig.reason) ||
        null;
    return {
        model: {
            kind,
            model,
            version,
            gate:
                typeof latest?.gate_status === 'string'
                    ? latest.gate_status
                    : gateConfig
                      ? text(gateConfig.status, 'unavailable')
                      : null,
            comparison: runs.length > 1 ? 'recorded' : 'not_recorded',
            diff: runs.length > 1 ? 'recorded' : 'not_recorded',
            rerun:
                latest && (latest.parent_run_id || latest.source_run_id)
                    ? 'recorded'
                    : runs.length > 0
                      ? 'not_recorded'
                      : null,
            reason: gateReason ?? (current ? null : gateReason),
        },
    };
}

function snapshotBatch(
    data: Record<string, unknown> | null,
    g: GovernanceCopy,
): GovernanceSnapshot {
    const response = asRecord(data?.jobs);
    if (!response) return { batch: { reason: g.generated.batchMissing } };
    const jobs = Array.isArray(response.jobs)
        ? response.jobs.filter(
              (item): item is Record<string, unknown> =>
                  asRecord(item) !== null,
          )
        : [];
    const active =
        jobs.find(
            (job) => !['completed', 'cancelled'].includes(text(job.status, '')),
        ) ?? jobs[0];
    if (!active) {
        return {
            batch: {
                state: null,
                estimate: null,
                gpu: null,
                reason:
                    (typeof response.reason === 'string' && response.reason) ||
                    g.generated.noBatchJobs,
            },
        };
    }
    const budgetPause = asRecord(active.budget_pause);
    const budgetDecision = asRecord(active.budget_decision);
    const gpuDecision = asRecord(active.gpu_decision);
    const estimateValue =
        budgetPause?.estimate ??
        budgetDecision?.estimate ??
        active.accepted_estimate;
    return {
        batch: {
            state: typeof active.status === 'string' ? active.status : null,
            estimate: typeof estimateValue === 'number' ? estimateValue : null,
            gpu:
                typeof gpuDecision?.status === 'string'
                    ? gpuDecision.status
                    : typeof active.gpu_status === 'string'
                      ? active.gpu_status
                      : null,
            reason:
                (typeof active.reason === 'string' && active.reason) ||
                (typeof response.reason === 'string' && response.reason) ||
                null,
        },
    };
}

function snapshotReview(
    data: Record<string, unknown> | null,
    g: GovernanceCopy,
): GovernanceSnapshot {
    const arbitration = asRecord(data?.arbitration);
    const queue = asRecord(data?.queue);
    const sampling = asRecord(data?.sampling);
    const report = asRecord(data?.report);
    if (!arbitration && !queue && !sampling) {
        return { review: { reason: g.generated.reviewMissing } };
    }
    const samplingStatus =
        sampling && typeof sampling.status === 'string'
            ? sampling.status
            : null;
    const samplingCurrent = asRecord(sampling?.current);
    const samplingValue =
        sampling?.status === 'recorded'
            ? `${localizeGovernanceToken(g, 'recorded')}${typeof samplingCurrent?.version === 'string' ? ` · ${samplingCurrent.version}` : ''}`
            : samplingStatus === null
              ? null
              : localizeGovernanceToken(g, samplingStatus);
    const reason = [
        arbitration?.reason,
        queue?.reason,
        sampling?.reason,
        report?.reason,
    ].find(
        (item): item is string =>
            typeof item === 'string' && item.trim().length > 0,
    );
    return {
        review: {
            arbitration: arbitration
                ? text(arbitration.status, 'unavailable')
                : null,
            queue: queue ? text(queue.status, 'unavailable') : null,
            sampling: samplingValue,
            samplingStatus,
            reason: reason ?? null,
        },
    };
}

function snapshotDelivery(
    data: Record<string, unknown> | null,
    g: GovernanceCopy,
): GovernanceSnapshot {
    const dashboard = asRecord(data?.dashboard);
    const dataCard = asRecord(data?.dataCard);
    const selfCheck = asRecord(data?.selfCheck);
    const authorization = asRecord(data?.authorization);
    const gradingBasis = asRecord(data?.gradingBasis);
    const deliveryPackage = asRecord(data?.package);
    if (
        !dashboard &&
        !dataCard &&
        !selfCheck &&
        !authorization &&
        !gradingBasis &&
        !deliveryPackage
    ) {
        return { delivery: { reason: g.generated.deliveryMissing } };
    }
    const reasons = [
        dashboard?.reason,
        dataCard?.reason,
        selfCheck?.reason,
        authorization?.reason,
        gradingBasis?.reason,
        deliveryPackage?.reason,
    ].filter(
        (item, index, list): item is string =>
            typeof item === 'string' &&
            item.trim().length > 0 &&
            list.indexOf(item) === index,
    );
    const grade =
        typeof authorization?.grade === 'string'
            ? authorization.grade
            : authorization
              ? text(authorization.status, 'not_recorded')
              : null;
    return {
        delivery: {
            dashboard: dashboard
                ? dashboard.total !== null && dashboard.total !== undefined
                    ? g.messages.findings(
                          typeof dashboard.total === 'number' ||
                              typeof dashboard.total === 'string'
                              ? dashboard.total
                              : String(dashboard.total),
                      )
                    : text(dashboard.status, 'unavailable')
                : null,
            dataCard: dataCard ? text(dataCard.status, 'unavailable') : null,
            selfCheck: selfCheck ? text(selfCheck.status, 'unavailable') : null,
            grade,
            gradingBasis: gradingBasis
                ? text(gradingBasis.status, 'unavailable')
                : null,
            package: deliveryPackage
                ? text(deliveryPackage.status, 'unavailable')
                : null,
            reason: reasons.length > 0 ? reasons.join(' · ') : null,
        },
    };
}

function snapshotMultimodal(
    data: Record<string, unknown> | null,
    g: GovernanceCopy,
): GovernanceSnapshot {
    const evidence = asRecord(data?.evidence);
    if (!evidence)
        return { multimodal: { reason: g.generated.multimodalMissing } };
    const adapter = asRecord(evidence.adapter);
    const thresholds = asRecord(evidence.thresholds);
    const alignment = asRecord(evidence.alignment);
    const contact =
        asRecord(evidence.contact) ??
        asRecord(asRecord(evidence.decisions)?.contact);
    const slip =
        asRecord(evidence.slip) ?? asRecord(asRecord(evidence.decisions)?.slip);
    const adapterText =
        adapter && (adapter.adapter_id || adapter.status)
            ? `${localizeGovernanceToken(g, text(adapter.status, 'unavailable'))}${
                  adapter.adapter_id ? ` · ${text(adapter.adapter_id)}` : ''
              }${adapter.version ? `@${text(adapter.version)}` : ''}`
            : null;
    const formatDecision = (record: Record<string, unknown> | null): string =>
        `${localizeGovernanceToken(g, text(record?.status, 'not_recorded'))} (${localizeGovernanceToken(
            g,
            text(record?.decision, 'indeterminate'),
        )})`;
    const decisionStatus =
        contact || slip
            ? g.messages.contactSlip(
                  formatDecision(contact),
                  formatDecision(slip),
              )
            : null;
    const reason =
        [
            evidence.reason,
            adapter?.reason,
            thresholds?.reason,
            alignment?.reason,
        ].find(
            (item): item is string =>
                typeof item === 'string' && item.trim().length > 0,
        ) ?? null;
    return {
        multimodal: {
            adapter: adapterText,
            thresholds: thresholds
                ? `${localizeGovernanceToken(g, text(thresholds.status, 'unavailable'))}${
                      thresholds.version ? ` · ${text(thresholds.version)}` : ''
                  }`
                : null,
            alignment:
                alignment && (alignment.status || alignment.recorded_status)
                    ? localizeGovernanceToken(
                          g,
                          text(
                              alignment.status ?? alignment.recorded_status,
                              'unavailable',
                          ),
                      )
                    : null,
            decision: decisionStatus,
            reason,
        },
    };
}

function snapshotForSection(
    section: GovernanceSection,
    data: Record<string, unknown> | null,
    g: GovernanceCopy,
): GovernanceSnapshot {
    if (section === 'golden') return snapshotGolden(data, g);
    if (section === 'model') return snapshotModel(data, g);
    if (section === 'batch') return snapshotBatch(data, g);
    if (section === 'review') return snapshotReview(data, g);
    if (section === 'delivery') return snapshotDelivery(data, g);
    return snapshotMultimodal(data, g);
}

function collectAudits(
    value: unknown,
    section: GovernanceSection,
    target: GovernanceAuditEntry[],
    seen: Set<string>,
    depth = 0,
): void {
    if (depth > 4 || value === null || value === undefined) return;
    if (Array.isArray(value)) {
        for (const item of value)
            collectAudits(item, section, target, seen, depth + 1);
        return;
    }
    const record = asRecord(value);
    if (!record) return;
    for (const key of ['audits', 'audit'] as const) {
        const candidate = record[key];
        const entries = Array.isArray(candidate)
            ? candidate
            : candidate
              ? [candidate]
              : [];
        for (const entry of entries) {
            const audit = asRecord(entry);
            if (!audit) continue;
            const action = typeof audit.action === 'string' ? audit.action : '';
            const at = typeof audit.at === 'string' ? audit.at : '';
            if (!action || !at) continue;
            const fingerprint = `${section}:${action}:${at}:${String(audit.target ?? '')}:${String(audit.actor ?? '')}`;
            if (seen.has(fingerprint)) continue;
            seen.add(fingerprint);
            const entryTarget =
                typeof audit.target === 'string' ? audit.target : '';
            const entryActor = text(audit.actor ?? audit.operator, 'server');
            const entryDetails = asRecord(audit.details);
            target.push({
                auditKey: fingerprint,
                action,
                ...(typeof audit.confirmation_action === 'string'
                    ? { confirmationAction: audit.confirmation_action }
                    : {}),
                target: entryTarget,
                actor: entryActor,
                at,
                reason: typeof audit.reason === 'string' ? audit.reason : '',
                summary:
                    typeof audit.reason === 'string' ? audit.reason : action,
                acceptedEstimate:
                    typeof audit.accepted_estimate === 'number'
                        ? audit.accepted_estimate
                        : null,
                section,
                ...(entryDetails ? { details: entryDetails } : {}),
            });
        }
    }
    for (const nested of Object.values(record)) {
        if (asRecord(nested) || Array.isArray(nested)) {
            collectAudits(nested, section, target, seen, depth + 1);
        }
    }
}

function sectionRequiresEpisode(section: GovernanceSection): boolean {
    return section === 'review' || section === 'multimodal';
}

export function useGovernancePanels(
    projectId: Ref<string | null> | ComputedRef<string | null>,
    episodeIndex: Ref<number | null> | ComputedRef<number | null>,
    copy?: MaybeRefOrGetter<Translation>,
) {
    const activeTranslation = computed<Translation>(
        () => toValue(copy) ?? translations.en,
    );
    const activeCopy = computed<GovernanceCopy>(
        () => activeTranslation.value.governance,
    );
    const sections = reactive<Record<GovernanceSection, SectionState>>({
        golden: { status: 'idle', snapshot: {}, data: null, error: null },
        model: { status: 'idle', snapshot: {}, data: null, error: null },
        batch: { status: 'idle', snapshot: {}, data: null, error: null },
        review: { status: 'idle', snapshot: {}, data: null, error: null },
        delivery: { status: 'idle', snapshot: {}, data: null, error: null },
        multimodal: { status: 'idle', snapshot: {}, data: null, error: null },
    });
    const activeSection = ref<GovernanceSection>('golden');
    const pendingConfirmation = ref<ConfirmationRequest | null>(null);
    const submitting = ref(false);
    const failedAction = ref<string | null>(null);

    const controllers = new Map<GovernanceSection, AbortController>();
    const sequences: Record<GovernanceSection, number> = {
        golden: 0,
        model: 0,
        batch: 0,
        review: 0,
        delivery: 0,
        multimodal: 0,
    };

    const audits: ComputedRef<GovernanceAuditEntry[]> = computed(() => {
        const collected: GovernanceAuditEntry[] = [];
        const seen = new Set<string>();
        for (const section of GOVERNANCE_SECTIONS) {
            const data = sections[section].data;
            if (data) collectAudits(data, section, collected, seen);
        }
        return collected.sort((left, right) => right.at.localeCompare(left.at));
    });

    const rows: ComputedRef<Record<GovernanceSection, PanelRow[]>> = computed(
        () => {
            const result = {} as Record<GovernanceSection, PanelRow[]>;
            for (const section of GOVERNANCE_SECTIONS) {
                result[section] = buildPanelRows(
                    section,
                    {
                        [section]: sections[section].snapshot,
                    } as GovernanceSnapshot,
                    activeCopy.value,
                );
            }
            return result;
        },
    );

    async function fetchSection(
        section: GovernanceSection,
        project: string,
        episode: number | null,
        signal: AbortSignal,
    ): Promise<Record<string, unknown>> {
        const options = { signal };
        if (section === 'golden') {
            return { golden: await getGoldenStatus(project, options) };
        }
        if (section === 'model') {
            const [runs, gateConfig, models] = await Promise.all([
                getModelRuns(project, options),
                getGateConfig(project, options),
                getModels(project, options),
            ]);
            return { runs, gateConfig, models };
        }
        if (section === 'batch') {
            return { jobs: await listBatchJobs(project, options) };
        }
        if (section === 'review') {
            if (episode === null) return {};
            const month = new Date().toISOString().slice(0, 7);
            const [arbitration, queue, sampling, report] = await Promise.all([
                getArbitration(project, episode, options),
                listReviewQueue(project, {}, options),
                getSamplingConfig(project, options),
                getSamplingReport(project, month, options),
            ]);
            return { arbitration, queue, sampling, report };
        }
        if (section === 'delivery') {
            const [
                dashboard,
                dataCard,
                selfCheck,
                authorization,
                gradingBasis,
                deliveryPackage,
            ] = await Promise.all([
                getDeliveryAuditDashboard(project, {}, options),
                getDeliveryDataCard(project, options),
                getDeliverySelfCheck(project, options),
                getDeliveryAuthorization(project, options),
                getDeliveryGradingBasis(project, options),
                getDeliveryPackage(project, options),
            ]);
            return {
                dashboard,
                dataCard,
                selfCheck,
                authorization,
                gradingBasis,
                package: deliveryPackage,
            };
        }
        if (episode === null) return {};
        return {
            evidence: await getMultimodalEvidence(project, episode, options),
        };
    }

    async function loadSection(section: GovernanceSection): Promise<void> {
        const project = projectId.value;
        const episode = episodeIndex.value;
        const state = sections[section];
        if (!project) {
            controllers.get(section)?.abort();
            state.status = 'ready';
            state.error = null;
            state.data = null;
            state.snapshot = { reason: activeCopy.value.generated.noProject };
            return;
        }
        if (
            sectionRequiresEpisode(section) &&
            (episode === null || episode === undefined)
        ) {
            controllers.get(section)?.abort();
            state.status = 'ready';
            state.error = null;
            state.data = null;
            state.snapshot = { reason: activeCopy.value.generated.noEpisode };
            return;
        }
        const sequence = ++sequences[section];
        controllers.get(section)?.abort();
        const controller = new AbortController();
        controllers.set(section, controller);
        state.status = 'loading';
        state.error = null;
        try {
            const data = await fetchSection(
                section,
                project,
                episode,
                controller.signal,
            );
            if (sequence !== sequences[section] || controller.signal.aborted)
                return;
            if (projectId.value !== project || episodeIndex.value !== episode)
                return;
            state.data = data;
            state.snapshot = (snapshotForSection(
                section,
                data,
                activeCopy.value,
            )[section] ?? {}) as Record<string, unknown>;
            state.status = 'ready';
        } catch (error) {
            if (
                sequence !== sequences[section] ||
                controller.signal.aborted ||
                isAbortError(error)
            ) {
                return;
            }
            if (projectId.value !== project || episodeIndex.value !== episode)
                return;
            state.status = 'error';
            state.error = failureMessage(error, activeCopy.value);
        }
    }

    async function ensureSection(section: GovernanceSection): Promise<void> {
        if (sections[section].status === 'idle') {
            await loadSection(section);
        }
    }

    async function refreshSections(
        list: GovernanceSection[] = GOVERNANCE_SECTIONS,
    ): Promise<void> {
        await Promise.all(list.map((section) => loadSection(section)));
    }

    function requestConfirmation(request: ConfirmationRequest): boolean {
        if (pendingConfirmation.value !== null || submitting.value)
            return false;
        pendingConfirmation.value = { ...request };
        failedAction.value = null;
        return true;
    }

    function cancelConfirmation(): void {
        if (submitting.value) return;
        pendingConfirmation.value = null;
        failedAction.value = null;
    }

    async function confirm(): Promise<boolean> {
        const request = pendingConfirmation.value;
        if (!request || submitting.value) return false;
        submitting.value = true;
        failedAction.value = null;
        try {
            await request.execute();
            pendingConfirmation.value = null;
            const targets = request.refresh?.length
                ? request.refresh
                : GOVERNANCE_SECTIONS;
            await refreshSections(targets);
            return true;
        } catch (error) {
            failedAction.value = `${request.action}: ${failureMessage(error, activeCopy.value)}`;
            return false;
        } finally {
            submitting.value = false;
        }
    }

    function recordFailure(action: string, reason: string): void {
        failedAction.value = `${action}: ${reason}`;
    }

    function reset(): void {
        for (const controller of controllers.values()) controller.abort();
        controllers.clear();
        for (const section of GOVERNANCE_SECTIONS) {
            sequences[section] += 1;
            sections[section].status = 'idle';
            sections[section].snapshot = {};
            sections[section].data = null;
            sections[section].error = null;
        }
        activeSection.value = 'golden';
        pendingConfirmation.value = null;
        submitting.value = false;
        failedAction.value = null;
    }

    watch([projectId, episodeIndex], () => {
        reset();
    });

    return {
        sections,
        activeSection,
        pendingConfirmation,
        submitting,
        audits,
        failedAction,
        rows,
        loadSection,
        ensureSection,
        refreshSections,
        requestConfirmation,
        cancelConfirmation,
        confirm,
        recordFailure,
        reset,
    };
}

export type GovernancePanelsController = ReturnType<typeof useGovernancePanels>;

export interface GovernanceAuditInput {
    audits?: GovernanceAuditRecord[];
}

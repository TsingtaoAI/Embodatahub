import type {
    CleaningSummary,
    Episode,
    FilterSummary,
    Project,
    ReportSignals,
} from '../api';

export function datasetName(path: string) {
    return (
        path
            .replace(/[\\/]+$/, '')
            .split(/[\\/]/)
            .pop() || path
    );
}

export function buildCleaningReport(
    project: Project,
    episodes: Episode[],
    summary: CleaningSummary,
    filters: FilterSummary | null,
    signals: ReportSignals | null,
    signalError: unknown,
) {
    return {
        generated_at: new Date().toISOString(),
        dataset: project.dataset,
        episode_statistics: {
            count: episodes.length,
            duration_seconds: episodes.reduce(
                (total, episode) => total + episode.duration_seconds,
                0,
            ),
            tasks: [
                ...new Set(
                    episodes
                        .flatMap((episode) => episode.tasks)
                        .filter(Boolean),
                ),
            ],
        },
        cleaning: summary,
        filters,
        signals: signals ?? {
            available: false,
            error:
                signalError instanceof Error
                    ? signalError.message
                    : 'signals unavailable',
        },
    };
}

export function downloadCleaningReport(
    filename: string,
    payload: ReturnType<typeof buildCleaningReport>,
) {
    const blob = new Blob([JSON.stringify(payload, null, 2)], {
        type: 'application/json',
    });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = `${filename}-cleaning-report.json`;
    document.body.append(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(url);
}

export function averageScores(summary: CleaningSummary) {
    const scores = summary.results
        .map((item) => item.score)
        .filter(
            (score): score is number =>
                typeof score === 'number' && Number.isFinite(score),
        );
    return scores.length > 0
        ? Math.round(
              (scores.reduce((sum, score) => sum + score, 0) / scores.length) *
                  100,
          )
        : null;
}

export function schemaRecord(value: unknown): Record<string, unknown> | null {
    return value !== null && typeof value === 'object' && !Array.isArray(value)
        ? (value as Record<string, unknown>)
        : null;
}

export function schemaString(
    schema: Record<string, unknown> | null,
    keys: string[],
) {
    for (const key of keys) {
        const value = schema?.[key];
        if (typeof value === 'string' && value.trim()) return value.trim();
    }
    return null;
}

export function schemaDescription(
    schema: Record<string, unknown> | null,
    fallback: string,
) {
    const shape =
        Array.isArray(schema?.shape) &&
        schema.shape.every((value) => typeof value === 'number')
            ? `[${schema.shape.join(', ')}]`
            : null;
    const dtype = typeof schema?.dtype === 'string' ? schema.dtype : null;
    return [shape, dtype].filter(Boolean).join(' · ') || fallback;
}

export function actionRepresentation(
    schema: Record<string, unknown> | null,
    fallback: string,
) {
    const declared = schemaString(schema, [
        'representation',
        'action_representation',
        'action_type',
        'control_mode',
    ]);
    if (declared) return declared;
    const motors = schemaRecord(schema?.names)?.motors;
    if (
        Array.isArray(motors) &&
        motors.some((name) => typeof name === 'string' && name.trim())
    )
        return 'Joint action';
    const names = Array.isArray(schema?.names) ? schema.names : [];
    if (
        names.some(
            (name) =>
                typeof name === 'string' && /eef|end.?effector/i.test(name),
        )
    )
        return 'EEF action · mode not declared';
    return fallback;
}

export function humanizeMetric(metric: string) {
    const labels: Record<string, string> = {
        visual_clarity: 'Visual clarity',
        smoothness: 'Smoothness',
        path_efficiency: 'Path efficiency',
        runtime: 'Runtime',
        actuator_saturation: 'Actuator saturation',
        sudden_change: 'Sudden change',
        state_action_alignment: 'State-action alignment',
        extreme_value: 'Extreme value',
        metadata_completeness: 'Metadata completeness',
    };
    return (
        labels[metric] ??
        metric
            .replaceAll('_', ' ')
            .replace(/^\w/, (letter) => letter.toUpperCase())
    );
}

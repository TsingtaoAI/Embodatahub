import { useMutation, useQuery, useQueryClient } from '@tanstack/vue-query';
import { computed, ref, watch, type Ref } from 'vue';
import {
    continueBudget,
    getCleaningSummary,
    getFilterSummary,
    runPipelineStream,
    type BudgetPaused,
    type CleaningSummary,
    type ExecutionFactorName,
    type FilterStageId,
    type FilterSummary,
    type Project,
    type VlmSettings,
} from '../api';

export const defaultStages: FilterStageId[] = [
    'visual_quality',
    'sudden_change',
    'state_action_alignment',
    'extreme_value',
    'metadata_completeness',
    'multimodal_alignment',
];

const defaultWeights: Record<string, number> = {
    visual_quality: 1.5,
    sudden_change: 1.5,
    state_action_alignment: 1.5,
    extreme_value: 2,
    kinematic_consistency: 2,
    orientation_alignment: 1,
    metadata_completeness: 1,
    multimodal_alignment: 1.5,
    task_success: 2,
};

export const defaultExecutionWeights: Record<ExecutionFactorName, number> = {
    cleanliness: 1,
    steadiness: 1,
    efficiency: 1,
};

function hasRecordedSummary(
    value: CleaningSummary | null | undefined,
): boolean {
    if (!value) return false;
    return value.results.some(
        (result) =>
            result.status !== 'unscored' ||
            result.score !== null ||
            result.findings.length > 0,
    );
}

export function useCleaning(
    project: Ref<Project | null>,
    vlm: Ref<VlmSettings>,
    vlmDirty: Ref<boolean>,
) {
    const queryClient = useQueryClient();
    const enabledStages = ref<FilterStageId[]>([...defaultStages]);
    const weights = ref({ ...defaultWeights });
    const executionWeights = ref<Record<ExecutionFactorName, number>>({
        ...defaultExecutionWeights,
    });
    const progress = ref(0);
    const summary = ref<CleaningSummary | null>(null);
    const filters = ref<FilterSummary | null>(null);
    const budgetPause = ref<BudgetPaused | null>(null);
    const pausedRunVariables = ref<number[] | undefined>(undefined);
    const continuePending = ref(false);
    const continueError = ref<Error | null>(null);

    const persistedSummary = useQuery({
        queryKey: computed(() => ['cleaning-summary', project.value?.id]),
        queryFn: async () => {
            const value = await getCleaningSummary(project.value!.id);
            return hasRecordedSummary(value) ? value : null;
        },
        enabled: computed(() => Boolean(project.value)),
        staleTime: 30_000,
    });
    const persistedFilters = useQuery({
        queryKey: computed(() => ['filter-summary', project.value?.id]),
        queryFn: () => getFilterSummary(project.value!.id),
        enabled: computed(
            () =>
                Boolean(project.value) && Boolean(persistedSummary.data.value),
        ),
        staleTime: 30_000,
    });

    const run = useMutation({
        mutationFn: (episodeIndexes?: number[]) => {
            if (!project.value) throw new Error('No dataset is open');
            const qualityWeights = Object.fromEntries(
                enabledStages.value.map((stage) => [
                    stage,
                    weights.value[stage] ?? 1,
                ]),
            );
            if (vlmDirty.value && vlm.value.enabled)
                qualityWeights.task_success = weights.value.task_success ?? 1;
            return runPipelineStream(
                project.value.id,
                vlmDirty.value ? vlm.value : undefined,
                episodeIndexes,
                {
                    enabled_filter_stages: enabledStages.value,
                    quality_weights: qualityWeights,
                    execution_weights: { ...executionWeights.value },
                },
                (event) => {
                    const ratio =
                        event.total > 0 ? event.completed / event.total : 0;
                    const completed =
                        event.phase === 'filters'
                            ? ratio * 50
                            : 50 + ratio * 50;
                    progress.value = Math.min(
                        100,
                        Math.max(0, Math.round(completed)),
                    );
                },
                (pause) => {
                    budgetPause.value = pause;
                    continueError.value = null;
                },
            );
        },
        onMutate: (episodeIndexes) => {
            progress.value = 0;
            budgetPause.value = null;
            pausedRunVariables.value = episodeIndexes;
            continueError.value = null;
        },
        onSuccess: (result) => {
            summary.value = result.cleaning.summary;
            filters.value = result.filters.summary;
            budgetPause.value = null;
            const projectId = project.value?.id;
            if (projectId) {
                queryClient.setQueryData(
                    ['cleaning-summary', projectId],
                    result.cleaning.summary,
                );
                queryClient.setQueryData(
                    ['filter-summary', projectId],
                    result.filters.summary,
                );
            }
        },
        onError: (error) => {
            const paused = (error as Error & { budgetPaused?: BudgetPaused })
                .budgetPaused;
            if (paused) budgetPause.value = paused;
        },
        onSettled: () => {
            progress.value = 0;
        },
    });

    async function continueRun() {
        const activeProject = project.value;
        const pause = budgetPause.value;
        if (!activeProject || !pause || continuePending.value) return;
        const variables = pausedRunVariables.value;
        continuePending.value = true;
        continueError.value = null;
        try {
            await continueBudget(activeProject.id, pause.estimated_cost);
            if (
                project.value?.id !== activeProject.id ||
                budgetPause.value !== pause
            )
                return;
            run.mutate(variables);
        } catch (error) {
            if (project.value?.id === activeProject.id) {
                continueError.value =
                    error instanceof Error ? error : new Error(String(error));
            }
        } finally {
            continuePending.value = false;
        }
    }

    watch(
        () => project.value,
        (currentProject) => {
            budgetPause.value = null;
            pausedRunVariables.value = undefined;
            continuePending.value = false;
            continueError.value = null;
            const kinematics = currentProject?.filter_config?.kinematics;
            const configured = Boolean(
                kinematics?.urdf_path &&
                kinematics.end_effector_link &&
                kinematics.joint_names.length > 0 &&
                kinematics.eef_position_indices.length > 0,
            );
            const savedStages =
                currentProject?.filter_config?.enabled_filter_stages ??
                defaultStages;
            enabledStages.value = [
                ...new Set(
                    configured
                        ? [...savedStages, 'kinematic_consistency']
                        : savedStages.filter(
                              (stage) => stage !== 'kinematic_consistency',
                          ),
                ),
            ] as FilterStageId[];
            weights.value = { ...defaultWeights };
            executionWeights.value = { ...defaultExecutionWeights };
        },
        { immediate: true },
    );

    watch(
        [() => project.value?.id, () => persistedSummary.data.value] as const,
        ([projectId, value]) => {
            if (!projectId) {
                summary.value = null;
                return;
            }
            if (run.isPending.value) return;
            summary.value = value ?? null;
        },
        { immediate: true },
    );
    watch(
        [() => project.value?.id, () => persistedFilters.data.value] as const,
        ([projectId, value]) => {
            if (!projectId) {
                filters.value = null;
                return;
            }
            if (run.isPending.value) return;
            filters.value = value ?? null;
        },
        { immediate: true },
    );

    const hasRun = computed(() => Boolean(summary.value));

    return {
        enabledStages,
        weights,
        executionWeights,
        progress,
        summary,
        filters,
        hasRun,
        budgetPause,
        continuePending,
        continueError,
        continueRun,
        run,
    };
}

export const governanceCopy = {
    en: {
        sectionAria: 'Governance section',
        sections: {
            golden: 'Golden & fidelity',
            model: 'Model lifecycle',
            batch: 'Batch & GPU',
            review: 'Review & sampling',
            delivery: 'Delivery',
            multimodal: 'Multimodal evidence',
        },
        tokens: {
            recorded: 'recorded',
            not_recorded: 'not_recorded',
            not_applicable: 'not_applicable',
            unavailable: 'unavailable',
            blocked: 'blocked',
            pending: 'pending',
            indeterminate: 'indeterminate',
            yes: 'yes',
            no: 'no',
            pass: 'pass',
            paused: 'paused',
            waiting: 'waiting',
            running: 'running',
            queued: 'queued',
            in_review: 'in_review',
            completed: 'completed',
            returned: 'returned',
            failed: 'failed',
            cancelled: 'cancelled',
            assembled: 'assembled',
            deterministic: 'deterministic',
            model: 'model',
            success: 'success',
            rejected: 'rejected',
            consistent: 'consistent',
            inconsistent: 'inconsistent',
            available: 'available',
            ready: 'ready',
            unrecorded: 'unrecorded',
            unverified: 'unverified',
            insufficient: 'insufficient',
            evaluated_empty: 'evaluated_empty',
            partial: 'partial',
            active: 'active',
            inactive: 'inactive',
            production: 'production',
            'not configured': 'not configured',
            real_only: 'real_only',
            synthetic_only: 'synthetic_only',
        },
        metricNames: {
            subgoal_agreement: 'subgoal_agreement',
            stage_boundary_error: 'stage_boundary_error',
            instruction_agreement: 'instruction_agreement',
            instruction_mismatch_recall: 'instruction_mismatch_recall',
            mistake_recall: 'mistake_recall',
            spearman_rank_correlation: 'spearman_rank_correlation',
        } as Record<string, string>,
        columns: {
            field: 'Field',
            value: 'Value',
            status: 'Status',
            action: 'Action',
            target: 'Target',
            actor: 'Actor',
            at: 'At',
            reason: 'Reason',
            item: 'Item',
            assignee: 'Assignee',
            selectionReason: 'Selection reason',
            version: 'Version',
            thresholds: 'Thresholds',
            reviewTypes: 'Review types',
            before: 'Before',
            after: 'After',
            beforeEvidence: 'Before evidence',
            afterEvidence: 'After evidence',
            beforeBinding: 'Before binding',
            afterBinding: 'After binding',
            episode: 'Episode',
            mode: 'Mode',
            attempts: 'Attempts',
            failureStage: 'Failure stage',
            cost: 'Cost',
            errorContext: 'Error context',
            model: 'Model',
            resultRun: 'Result run',
            agreement: 'Agreement',
            comparedItems: 'Compared items',
            differences: 'Differences',
            metrics: 'Metrics',
            failureDetails: 'Failure details',
            episodeOrItem: 'Episode / item',
        },
        rows: {
            goldenCorpus: 'Golden corpus',
            frozen: 'Frozen',
            metricStatus: 'Metric status',
            fidelity: 'Fidelity',
            fieldDictionary: 'Field dictionary',
            report: 'Report',
            model: 'Model',
            version: 'Version',
            producerKind: 'Producer kind',
            goldenGate: 'Golden gate',
            comparison: 'Same-batch comparison',
            diff: 'Version diff',
            rerun: 'Recorded-version rerun',
            batchState: 'Batch state',
            acceptedEstimate: 'Accepted estimate',
            gpu: 'GPU admission',
            arbitration: 'Arbitration',
            queue: 'Manual review queue',
            sampling: 'Sampling report',
            dashboard: 'Audit dashboard',
            card: 'Data card',
            selfCheck: 'Eight-dimension self-check',
            grade: 'Graded authorization',
            basis: 'Grading basis',
            package: 'Delivery package',
            adapter: 'v2 truth adapter',
            thresholds: 'Alignment thresholds',
            alignment: 'Alignment state',
            decision: 'Contact/slip decision',
        },
        messages: {
            loadFailed: (section: string, error: string) =>
                `Failed to load ${section}: ${error}`,
            blocked: (section: string) =>
                `${section}: some values are unavailable or blocked; no default is shown.`,
            noData: (section: string) => `${section}: no data recorded`,
            refreshFailed: (error: string) => `Refresh failed: ${error}`,
            actionFailed: (failed: string) => `Action failed: ${failed}`,
            diffUnavailable: (error: string) => `Diff unavailable: ${error}`,
            diffStatus: (status: string, reason: string) =>
                `Diff status: ${status}${reason ? ` — ${reason}` : ''}`,
            batchProgress: (
                completed: number,
                total: number,
                pending: number,
            ) => `${completed}/${total} completed · ${pending} pending`,
            findings: (count: number | string) => `${count} findings`,
            contactSlip: (contact: string, slip: string) =>
                `contact: ${contact} · slip: ${slip}`,
        },
        ui: {
            retry: 'Retry',
            currentVersion: 'Current version',
            confirmationTarget: 'Confirmation target',
            overallStatus: 'Overall status',
            alignment: 'Alignment',
            contactSlip: 'Contact / slip',
            multiModelExecution: 'Multi-model execution',
            unknown: 'unknown',
            goldenNoMetric:
                'No golden metric is recorded; formal metrics stay unavailable.',
            gateConfiguration: 'Gate configuration',
            gateConfigUnavailable: (reason: string) =>
                `Gate configuration is unavailable: ${reason}`,
            noGateConfigVersion: 'No gate configuration version is recorded',
            sameBatchComparison: 'Same-batch model comparison',
            comparisonRunIds: 'Comparison run ids',
            runIdPlaceholder: 'run-id-1, run-id-2',
            loadComparison: 'Load comparison',
            runModelsOnSharedBatch: 'Run models on shared batch',
            perModelFailureWarning:
                'Per-model failure and metric details were not returned by the comparison API',
            perModelVersionWarning:
                'Per-model versions or costs were not returned by the comparison API',
            modelResultDiff: 'Model result diff',
            noModelRunForDiff: 'No recorded model run is available for diff.',
            fromRun: 'From run',
            toRun: 'To run',
            diffFromRun: 'Diff from run',
            diffToRun: 'Diff to run',
            viewDiff: 'View diff',
            versionSources: 'Version sources',
            added: 'Added:',
            removed: 'Removed:',
            unchanged: 'Unchanged:',
            none: 'none',
            noChangedItem: 'No changed item.',
            reviewQueueItems: 'Review queue items',
            multimodalEvidenceState: 'Multimodal evidence state',
            actionsTitle: (section: string) => `${section} actions`,
            actionReason: 'Action reason',
            actionReasonPlaceholder:
                'Required reason recorded in the server audit',
            arbitration: 'Arbitration',
            reviewsJson: 'Reviews JSON',
            arbitrationReviews: 'Arbitration reviews',
            openArbitration: 'Open arbitration',
            finalConclusion: 'Final conclusion',
            concludeArbitration: 'Conclude arbitration',
            concludeApprove: 'approve',
            concludeReject: 'reject',
            manualReviewQueue: 'Manual review queue',
            selectionReason: 'Selection reason',
            queueSelectionReason: 'Queue selection reason',
            assignee: 'Assignee',
            queueAssignee: 'Queue assignee',
            itemIdOptional: 'Item id (optional)',
            queueItemId: 'Queue item id',
            createQueueItem: 'Create queue item',
            transitionItemId: 'Transition item id',
            transitionStatus: 'Transition status',
            transitionReviewItem: 'Transition review item',
            reviewSampling: 'Review sampling',
            samplingVersion: 'Sampling version',
            samplingRatio: 'Sampling ratio',
            minimumSample: 'Minimum sample',
            samplingMinimumSample: 'Sampling minimum sample',
            monthBoundaryDay: 'Month boundary day',
            samplingBoundaryDay: 'Sampling boundary day',
            saveSamplingVersion: 'Save sampling version',
            rollbackSamplingVersion: 'Rollback sampling version',
            rollbackSampling: 'Rollback sampling',
            gateConfigChanges: 'Gate configuration changes',
            newGateConfigVersion: 'New gate config version',
            gateConfigVersion: 'Gate config version',
            thresholdsJson: 'Thresholds JSON',
            gateConfigThresholds: 'Gate config thresholds',
            reviewTypesCommaSeparated: 'Review types (comma separated)',
            gateConfigReviewTypes: 'Gate config review types',
            saveGateConfig: 'Save gate config',
            rollbackGateConfigVersion: 'Rollback gate config version',
            rollbackGateConfig: 'Rollback gate config',
            modelLifecycleAndGate: 'Model lifecycle and gate',
            rerunSourceRun: 'Rerun source run',
            rerunVersion: 'Rerun version',
            recordedRerunResponse: 'Recorded rerun response',
            rerunNoCostWarning:
                'Rerun was recorded without a new execution or measured cost',
            registerModel: 'Register model',
            registerVersion: 'Register version',
            registerModelVersion: 'Register model version',
            deprecateModel: 'Deprecate model',
            modelId: 'Model id',
            modelVersion: 'Model version',
            deprecateVersion: 'Deprecate version',
            rollbackModel: 'Rollback model',
            baselineRun: 'Baseline run',
            gateBaselineRun: 'Gate baseline run',
            candidateRun: 'Candidate run',
            gateCandidateRun: 'Gate candidate run',
            evaluateGate: 'Evaluate gate',
            loadBatchDetail: 'Load batch detail',
            refreshProgress: 'Refresh progress',
            batchJobId: 'Batch job id',
            batchEpisodeIds: 'Episode ids (comma separated)',
            batchConfigVersion: 'Config version',
            acceptedEstimate: 'Accepted estimate',
            batchAcceptedEstimate: 'Batch accepted estimate',
            createBatchJob: 'Create batch job',
            resumeBatch: 'Resume batch',
            continueBatch: 'Continue batch',
            cancelBatch: 'Cancel batch',
            authorizationGrade: 'Authorization grade',
            gradeRealOnly: 'real_only',
            gradeSyntheticOnly: 'synthetic_only',
            changeAuthorization: 'Change authorization',
            assemblePackage: 'Assemble package',
            serverAudit: 'Server audit',
            confirmActionFallback: 'action',
            confirmTitle: (action: string) => `Confirm ${action}`,
            confirm: 'Confirm',
            cancel: 'Cancel',
            modalAction: 'Action:',
            modalTarget: 'Target:',
            modalSummary: 'Summary:',
            modalImpact: 'Impact:',
            modalAcceptedEstimate: 'Accepted estimate:',
            modalReason: 'Reason:',
            defaultImpact:
                'The server validates the confirmation target, reason and current state before changing recorded governance.',
        },
        batchDetail: {
            job: 'Job',
            state: 'State',
            executorMode: 'Executor mode',
            costTotal: 'Cost total',
            executionBoundary: 'Execution boundary',
            budgetReason: 'Budget reason',
            gpuAdmission: 'GPU admission',
        },
        comparisonSummary: {
            status: 'Status',
            agreement: 'Agreement',
            comparedItems: 'Compared items',
            differences: 'Differences',
        },
        multiModelSummary: {
            snapshot: 'Shared input snapshot',
            episodes: 'Episodes',
            comparison: 'Comparison',
        },
        validation: {
            reasonRequired: 'reason is required before confirmation',
            numberRequired: (field: string) => `${field} must be a number`,
            nonNegativeInteger: (field: string) =>
                `${field} must be a non-negative integer`,
            arbitrationJson: 'Arbitration reviews must be valid JSON',
            arbitrationArray: 'Arbitration reviews must be a JSON array',
            selectionReasonRequired: 'selection reason is required',
            assigneeRequired: 'assignee is required',
            transitionItemRequired: 'transition item id is required',
            samplingVersionRequired: 'sampling version is required',
            rollbackSamplingRequired: 'rollback sampling version is required',
            rerunSourceRequired: 'rerun source run is required',
            multiModelRunsRequired: 'at least two source run ids are required',
            modelVersionRequired: 'model and version are required',
            baselineCandidateRequired:
                'baseline and candidate runs are required',
            gateConfigVersionRequired: 'gate config version is required',
            thresholdsJson: 'thresholds must be valid JSON',
            thresholdsObject: 'thresholds must be a non-empty JSON object',
            reviewTypesRequired: 'review types must declare at least one type',
            rollbackGateConfigRequired:
                'rollback gate config version is required',
            episodeIdsRequired: 'episode ids are required',
            batchConfigVersionRequired: 'batch config version is required',
            batchJobIdRequired: 'batch job id is required',
            acceptedEstimateRequired:
                'accepted estimate is required before continuing a paused batch',
            batchDetailJobIdRequired: 'Enter a batch job id first.',
            fieldSamplingRatio: 'sampling ratio',
            fieldMinimumSample: 'minimum sample',
            fieldMonthBoundaryDay: 'month boundary day',
            fieldAcceptedEstimate: 'accepted estimate',
        },
        confirmations: {
            openArbitrationSummary: 'Open arbitration for conflicting reviews',
            openArbitrationImpact:
                'The episode review state becomes pending/arbitrating until an explicit conclusion is recorded.',
            concludeArbitrationSummary: (conclusion: string) =>
                `Conclude arbitration with final conclusion ${conclusion}`,
            concludeArbitrationImpact:
                'The effective review state changes to the final conclusion; the recorded conclusion cannot be replaced.',
            createQueueItemSummary: (episode: number) =>
                `Add a manual review queue item for episode ${episode}`,
            createQueueItemImpact:
                'The queue item is recorded without changing the review gate or episode status.',
            transitionQueueSummary: (itemId: string, status: string) =>
                `Transition review item ${itemId} to ${status}`,
            transitionQueueImpact:
                'The queue item changes state with an actor/time/reason transition history entry; the review gate is unchanged.',
            saveSamplingSummary: (version: string) =>
                `Append sampling configuration version ${version}`,
            saveSamplingImpact:
                'A new sampling version becomes current; historical versions and audits remain recorded.',
            rollbackSamplingSummary: (version: string) =>
                `Roll back sampling configuration to version ${version}`,
            rollbackSamplingImpact:
                'The current sampling configuration returns to the selected historical version; history is preserved.',
            rerunModelSummary: (source: string) =>
                `Create a recorded-version rerun from ${source}`,
            rerunModelImpact:
                'A new run is recorded using the recorded source run version; prior runs remain unchanged.',
            runMultiModelSummary: (count: number) =>
                `Run ${count} model versions on one shared episode batch`,
            runMultiModelImpact:
                'Creates new result runs for the selected recorded versions and records each model failure independently.',
            registerModelSummary: (model: string, version: string) =>
                `Register model version ${model}@${version}`,
            registerModelImpact:
                'The model lifecycle records the new version and keeps every earlier version and audit.',
            deprecateModelSummary: (model: string, version: string) =>
                `Deprecate ${model}@${version}`,
            deprecateModelImpact:
                'The version becomes non-retained for new reruns/gates but remains in lifecycle history.',
            rollbackModelSummary: (model: string, version: string) =>
                `Roll back ${model} to retained version ${version}`,
            rollbackModelImpact:
                'The active model version changes to the selected retained version; earlier lifecycle audit entries stay recorded.',
            evaluateGateSummary: (baseline: string, candidate: string) =>
                `Evaluate regression gate for baseline ${baseline} and candidate ${candidate}`,
            evaluateGateImpact:
                'A gate result is recorded with the current gate configuration version; blocked or unavailable gates produce no release permission.',
            saveGateConfigSummary: (version: string) =>
                `Record gate configuration version ${version}`,
            saveGateConfigImpact: (currentVersion: string, version: string) =>
                `Current gate configuration ${currentVersion} is replaced by version ${version}; historical gate results keep their recorded config version.`,
            rollbackGateConfigSummary: (version: string) =>
                `Roll back gate configuration to version ${version}`,
            rollbackGateConfigImpact:
                'The current gate configuration returns to the selected historical version; history and recorded gate results are not rewritten.',
            createBatchJobSummary: (count: number) =>
                `Create batch job for ${count} episode(s)`,
            createBatchJobImpact:
                'The batch job is queued or paused according to recorded budget and GPU admission; no executor result is fabricated.',
            resumeBatchSummary: (jobId: string) => `Resume batch job ${jobId}`,
            resumeBatchImpact:
                'Unfinished episodes resume while completed items are skipped; duplicate billing is prevented.',
            continueBatchSummary: (jobId: string, estimate: number | null) =>
                `Continue paused batch job ${jobId} with accepted estimate ${estimate}`,
            continueBatchImpact:
                'The explicit accepted estimate is recorded in the audit and checked before remaining episodes continue.',
            cancelBatchSummary: (jobId: string) => `Cancel batch job ${jobId}`,
            cancelBatchImpact:
                'The batch job reaches a cancelled terminal state and in-flight recorded results are retained.',
            changeAuthorizationSummary: (grade: string) =>
                `Set graded delivery authorization to ${grade}`,
            changeAuthorizationImpact:
                'Only administrators can change the grade; the previous and new grade are recorded in the server audit and graded access applies immediately.',
            assemblePackageSummary:
                'Assemble the delivery package from recorded required members',
            assemblePackageImpact:
                'Missing required members keep the package blocked with HTTP 409; a complete package records its manifest digest and server audit.',
        },
        generated: {
            noProject:
                'no project is selected; governance state is unavailable',
            noEpisode:
                'no episode is selected; episode governance state is unavailable',
            goldenMissing: 'golden status is unavailable',
            batchMissing: 'batch jobs are unavailable',
            noBatchJobs: 'no batch jobs are recorded',
            reviewMissing: 'review governance is unavailable',
            deliveryMissing: 'delivery governance is unavailable',
            multimodalMissing: 'multimodal evidence is unavailable',
            noReasonRecorded: 'no reason recorded',
            requestFailed: 'request failed',
            notRecordedLower: 'not recorded',
        },
        reasons: {
            'no golden corpus binding is recorded for this project':
                'no golden corpus binding is recorded for this project',
            'golden corpus is not frozen': 'golden corpus is not frozen',
            'golden binding is missing corpus_id or version':
                'golden binding is missing corpus_id or version',
            'golden corpus is unavailable': 'golden corpus is unavailable',
            'golden report is unavailable': 'golden report is unavailable',
            'no golden acceptance report is recorded':
                'no golden acceptance report is recorded',
            'no formal golden acceptance report is recorded':
                'no formal golden acceptance report is recorded',
            'no batch jobs are recorded for this project':
                'no batch jobs are recorded for this project',
            'no batch jobs are recorded': 'no batch jobs are recorded',
            'batch execution target is not configured':
                'batch execution target is not configured',
            'graded authorization is not recorded for this project':
                'graded authorization is not recorded for this project',
            'graded authorization is not recorded':
                'graded authorization is not recorded',
            'required delivery members are missing':
                'required delivery members are missing',
            'no multimodal adapter binding is recorded':
                'no multimodal adapter binding is recorded',
            'no multimodal adapter binding': 'no multimodal adapter binding',
            'no multimodal alignment result is recorded for this episode':
                'no multimodal alignment result is recorded for this episode',
            'alignment thresholds are unavailable; success cannot be confirmed':
                'alignment thresholds are unavailable; success cannot be confirmed',
            'alignment result is unavailable':
                'alignment result is unavailable',
            'no fidelity dimension is recorded for this project':
                'no fidelity dimension is recorded for this project',
            'no production MotionCore artifact is recorded':
                'no production MotionCore artifact is recorded',
            'no audit findings or evaluated quality results are recorded for this project':
                'no audit findings or evaluated quality results are recorded for this project',
            'delivery package is blocked by missing members':
                'delivery package is blocked by missing members',
        } as Record<string, string>,
    },
    zh: {
        sectionAria: '治理分区',
        sections: {
            golden: '金标准与保真度',
            model: '模型生命周期',
            batch: '批处理与 GPU',
            review: '审核与抽样',
            delivery: '交付',
            multimodal: '多模态证据',
        },
        tokens: {
            recorded: '已记录',
            not_recorded: '未记录',
            not_applicable: '不适用',
            unavailable: '不可用',
            blocked: '已阻塞',
            pending: '待处理',
            indeterminate: '不确定',
            yes: '是',
            no: '否',
            pass: '通过',
            paused: '已暂停',
            waiting: '等待中',
            running: '运行中',
            queued: '排队中',
            in_review: '审核中',
            completed: '已完成',
            returned: '已退回',
            failed: '失败',
            cancelled: '已取消',
            assembled: '已组装',
            deterministic: '确定性',
            model: '模型',
            success: '成功',
            rejected: '已驳回',
            consistent: '一致',
            inconsistent: '不一致',
            available: '可用',
            ready: '就绪',
            unrecorded: '未记录',
            unverified: '未验证',
            insufficient: '不足',
            evaluated_empty: '已评估但为空',
            partial: '部分完成',
            active: '启用',
            inactive: '停用',
            production: '生产',
            'not configured': '未配置',
            real_only: '仅真实数据',
            synthetic_only: '仅合成数据',
        },
        metricNames: {
            subgoal_agreement: '子目标一致性',
            stage_boundary_error: '阶段边界误差',
            instruction_agreement: '指令一致性',
            instruction_mismatch_recall: '指令不匹配召回率',
            mistake_recall: '错误召回率',
            spearman_rank_correlation: 'Spearman 排序相关性',
        } as Record<string, string>,
        columns: {
            field: '字段',
            value: '值',
            status: '状态',
            action: '操作',
            target: '目标',
            actor: '操作人',
            at: '时间',
            reason: '原因',
            item: '条目',
            assignee: '负责人',
            selectionReason: '选取原因',
            version: '版本',
            thresholds: '阈值',
            reviewTypes: '审核类型',
            before: '变更前',
            after: '变更后',
            beforeEvidence: '变更前证据',
            afterEvidence: '变更后证据',
            beforeBinding: '变更前绑定',
            afterBinding: '变更后绑定',
            episode: 'Episode',
            mode: '模式',
            attempts: '尝试次数',
            failureStage: '失败阶段',
            cost: '成本',
            errorContext: '错误上下文',
            model: '模型',
            resultRun: '结果 run',
            agreement: '一致率',
            comparedItems: '对比条目数',
            differences: '差异数',
            metrics: '指标',
            failureDetails: '失败详情',
            episodeOrItem: 'Episode / 条目',
        },
        rows: {
            goldenCorpus: '金标准语料库',
            frozen: '已冻结',
            metricStatus: '指标状态',
            fidelity: '保真度',
            fieldDictionary: '字段字典',
            report: '验收报告',
            model: '模型',
            version: '版本',
            producerKind: '生产方类型',
            goldenGate: '金标准门禁',
            comparison: '同批次对比',
            diff: '版本差异',
            rerun: '已记录版本重跑',
            batchState: '批处理状态',
            acceptedEstimate: '已接受估算',
            gpu: 'GPU 准入',
            arbitration: '仲裁',
            queue: '人工审核队列',
            sampling: '抽样报告',
            dashboard: '审计总览',
            card: '数据卡',
            selfCheck: '八维自检',
            grade: '分级授权',
            basis: '分级依据',
            package: '交付包',
            adapter: 'v2 真值适配器',
            thresholds: '对齐阈值',
            alignment: '对齐状态',
            decision: '接触/滑动判定',
        },
        messages: {
            loadFailed: (section: string, error: string) =>
                `${section}加载失败：${error}`,
            blocked: (section: string) =>
                `${section}：部分值不可用或已阻塞，不显示默认值。`,
            noData: (section: string) => `${section}：暂无记录`,
            refreshFailed: (error: string) => `刷新失败：${error}`,
            actionFailed: (failed: string) => `操作失败：${failed}`,
            diffUnavailable: (error: string) => `差异不可用：${error}`,
            diffStatus: (status: string, reason: string) =>
                `差异状态：${status}${reason ? ` — ${reason}` : ''}`,
            batchProgress: (
                completed: number,
                total: number,
                pending: number,
            ) => `已完成 ${completed}/${total} · 待处理 ${pending}`,
            findings: (count: number | string) => `${count} 项发现`,
            contactSlip: (contact: string, slip: string) =>
                `接触：${contact} · 滑动：${slip}`,
        },
        ui: {
            retry: '重试',
            currentVersion: '当前版本',
            confirmationTarget: '确认目标',
            overallStatus: '总体状态',
            alignment: '对齐',
            contactSlip: '接触/滑动',
            multiModelExecution: '多模型执行',
            unknown: '未知',
            goldenNoMetric: '尚未记录金标准指标，正式指标保持不可用。',
            gateConfiguration: '门禁配置',
            gateConfigUnavailable: (reason: string) =>
                `门禁配置不可用：${reason}`,
            noGateConfigVersion: '尚未记录门禁配置版本',
            sameBatchComparison: '同批次模型对比',
            comparisonRunIds: '对比 run ID',
            runIdPlaceholder: 'run-id-1, run-id-2',
            loadComparison: '加载对比',
            runModelsOnSharedBatch: '在同批次上运行模型',
            perModelFailureWarning: '对比接口未返回各模型的失败与指标详情',
            perModelVersionWarning: '对比接口未返回各模型版本或成本',
            modelResultDiff: '模型结果差异',
            noModelRunForDiff: '没有可用于差异对比的已记录模型 run。',
            fromRun: '基准 run',
            toRun: '对比 run',
            diffFromRun: '差异基准 run',
            diffToRun: '差异对比 run',
            viewDiff: '查看差异',
            versionSources: '版本来源',
            added: '新增：',
            removed: '移除：',
            unchanged: '未变：',
            none: '无',
            noChangedItem: '没有变更项。',
            reviewQueueItems: '审核队列条目',
            multimodalEvidenceState: '多模态证据状态',
            actionsTitle: (section: string) => `${section}操作`,
            actionReason: '操作原因',
            actionReasonPlaceholder: '必填，会记录到服务端审计',
            arbitration: '仲裁',
            reviewsJson: '评审 JSON',
            arbitrationReviews: '仲裁评审',
            openArbitration: '发起仲裁',
            finalConclusion: '最终结论',
            concludeArbitration: '提交仲裁结论',
            concludeApprove: '批准',
            concludeReject: '驳回',
            manualReviewQueue: '人工审核队列',
            selectionReason: '选取原因',
            queueSelectionReason: '队列选取原因',
            assignee: '负责人',
            queueAssignee: '队列负责人',
            itemIdOptional: '条目 ID（可选）',
            queueItemId: '队列条目 ID',
            createQueueItem: '创建队列条目',
            transitionItemId: '流转条目 ID',
            transitionStatus: '流转状态',
            transitionReviewItem: '流转审核条目',
            reviewSampling: '审核抽样',
            samplingVersion: '抽样版本',
            samplingRatio: '抽样比例',
            minimumSample: '最小样本数',
            samplingMinimumSample: '抽样最小样本数',
            monthBoundaryDay: '月度边界日',
            samplingBoundaryDay: '抽样边界日',
            saveSamplingVersion: '保存抽样版本',
            rollbackSamplingVersion: '回滚抽样版本',
            rollbackSampling: '回滚抽样',
            gateConfigChanges: '门禁配置变更',
            newGateConfigVersion: '新门禁配置版本',
            gateConfigVersion: '门禁配置版本',
            thresholdsJson: '阈值 JSON',
            gateConfigThresholds: '门禁配置阈值',
            reviewTypesCommaSeparated: '审核类型（逗号分隔）',
            gateConfigReviewTypes: '门禁配置审核类型',
            saveGateConfig: '保存门禁配置',
            rollbackGateConfigVersion: '回滚门禁配置版本',
            rollbackGateConfig: '回滚门禁配置',
            modelLifecycleAndGate: '模型生命周期与门禁',
            rerunSourceRun: '重跑来源 run',
            rerunVersion: '重跑版本',
            recordedRerunResponse: '已记录的重跑响应',
            rerunNoCostWarning: '已记录重跑，但没有新的执行或实测成本',
            registerModel: '注册模型',
            registerVersion: '注册版本',
            registerModelVersion: '注册模型版本',
            deprecateModel: '废弃模型',
            modelId: '模型 ID',
            modelVersion: '模型版本',
            deprecateVersion: '废弃版本',
            rollbackModel: '回滚模型',
            baselineRun: '基线 run',
            gateBaselineRun: '门禁基线 run',
            candidateRun: '候选 run',
            gateCandidateRun: '门禁候选 run',
            evaluateGate: '评估门禁',
            loadBatchDetail: '加载批处理详情',
            refreshProgress: '刷新进度',
            batchJobId: '批处理任务 ID',
            batchEpisodeIds: 'Episode ID（逗号分隔）',
            batchConfigVersion: '配置版本',
            acceptedEstimate: '已接受估算',
            batchAcceptedEstimate: '批处理已接受估算',
            createBatchJob: '创建批处理任务',
            resumeBatch: '恢复批处理',
            continueBatch: '继续批处理',
            cancelBatch: '取消批处理',
            authorizationGrade: '授权等级',
            gradeRealOnly: '仅真实数据',
            gradeSyntheticOnly: '仅合成数据',
            changeAuthorization: '变更授权',
            assemblePackage: '组装交付包',
            serverAudit: '服务端审计',
            confirmActionFallback: '操作',
            confirmTitle: (action: string) => `确认 ${action}`,
            confirm: '确认',
            cancel: '取消',
            modalAction: '操作：',
            modalTarget: '目标：',
            modalSummary: '摘要：',
            modalImpact: '影响：',
            modalAcceptedEstimate: '已接受估算：',
            modalReason: '原因：',
            defaultImpact:
                '服务端会先校验确认目标、原因和当前状态，再修改已记录的治理状态。',
        },
        batchDetail: {
            job: '任务',
            state: '状态',
            executorMode: '执行器模式',
            costTotal: '总成本',
            executionBoundary: '执行边界',
            budgetReason: '预算原因',
            gpuAdmission: 'GPU 准入',
        },
        comparisonSummary: {
            status: '状态',
            agreement: '一致率',
            comparedItems: '对比条目数',
            differences: '差异数',
        },
        multiModelSummary: {
            snapshot: '共享输入快照',
            episodes: 'Episodes',
            comparison: '对比结果',
        },
        validation: {
            reasonRequired: '确认前必须填写原因',
            numberRequired: (field: string) => `${field}必须是数字`,
            nonNegativeInteger: (field: string) => `${field}必须是非负整数`,
            arbitrationJson: '仲裁评审必须是合法的 JSON',
            arbitrationArray: '仲裁评审必须是 JSON 数组',
            selectionReasonRequired: '必须填写选取原因',
            assigneeRequired: '必须填写负责人',
            transitionItemRequired: '必须填写流转条目 ID',
            samplingVersionRequired: '必须填写抽样版本',
            rollbackSamplingRequired: '必须填写回滚抽样版本',
            rerunSourceRequired: '必须填写重跑来源 run',
            multiModelRunsRequired: '至少需要两个来源 run ID',
            modelVersionRequired: '必须填写模型和版本',
            baselineCandidateRequired: '必须填写基线 run 和候选 run',
            gateConfigVersionRequired: '必须填写门禁配置版本',
            thresholdsJson: '阈值必须是合法的 JSON',
            thresholdsObject: '阈值必须是非空 JSON 对象',
            reviewTypesRequired: '审核类型至少需要一项',
            rollbackGateConfigRequired: '必须填写回滚门禁配置版本',
            episodeIdsRequired: '必须填写 Episode ID',
            batchConfigVersionRequired: '必须填写批处理配置版本',
            batchJobIdRequired: '必须填写批处理任务 ID',
            acceptedEstimateRequired: '继续已暂停的批处理前必须填写已接受估算',
            batchDetailJobIdRequired: '请先填写批处理任务 ID。',
            fieldSamplingRatio: '抽样比例',
            fieldMinimumSample: '最小样本数',
            fieldMonthBoundaryDay: '月度边界日',
            fieldAcceptedEstimate: '已接受估算',
        },
        confirmations: {
            openArbitrationSummary: '对存在冲突的评审发起仲裁',
            openArbitrationImpact:
                'Episode 的审核状态会变为待处理/仲裁中，直到记录明确的最终结论。',
            concludeArbitrationSummary: (conclusion: string) =>
                `以最终结论 ${conclusion} 结束仲裁`,
            concludeArbitrationImpact:
                '有效审核状态会变更为最终结论；已记录的结论不可替换。',
            createQueueItemSummary: (episode: number) =>
                `为 Episode ${episode} 增加人工审核队列条目`,
            createQueueItemImpact:
                '会记录该队列条目，但不会改变审核门禁或 Episode 状态。',
            transitionQueueSummary: (itemId: string, status: string) =>
                `将审核条目 ${itemId} 流转到 ${status}`,
            transitionQueueImpact:
                '队列条目会记录操作人、时间和原因的流转历史；审核门禁不变。',
            saveSamplingSummary: (version: string) =>
                `追加抽样配置版本 ${version}`,
            saveSamplingImpact: '新的抽样版本将生效；历史版本和审计记录保留。',
            rollbackSamplingSummary: (version: string) =>
                `将抽样配置回滚到版本 ${version}`,
            rollbackSamplingImpact:
                '当前抽样配置会回到所选历史版本；历史记录保留。',
            rerunModelSummary: (source: string) =>
                `基于 ${source} 创建已记录版本重跑`,
            rerunModelImpact:
                '会使用已记录的来源 run 版本创建新 run；原有 run 保持不变。',
            runMultiModelSummary: (count: number) =>
                `在同一个人工 Episode 批次上运行 ${count} 个模型版本`,
            runMultiModelImpact:
                '为所选已记录版本创建新的结果 run，并分别记录每个模型的失败。',
            registerModelSummary: (model: string, version: string) =>
                `注册模型版本 ${model}@${version}`,
            registerModelImpact:
                '模型生命周期会记录新版本，并保留所有历史版本和审计记录。',
            deprecateModelSummary: (model: string, version: string) =>
                `废弃 ${model}@${version}`,
            deprecateModelImpact:
                '该版本不再用于新的重跑或门禁，但仍保留在生命周期历史中。',
            rollbackModelSummary: (model: string, version: string) =>
                `将 ${model} 回滚到保留版本 ${version}`,
            rollbackModelImpact:
                '生效模型版本会切换到所选保留版本；之前的生命周期审计记录保留。',
            evaluateGateSummary: (baseline: string, candidate: string) =>
                `评估基线 ${baseline} 与候选 ${candidate} 的回归门禁`,
            evaluateGateImpact:
                '会记录一次门禁结果及其当前门禁配置版本；阻塞或不可用的门禁不会产生发布许可。',
            saveGateConfigSummary: (version: string) =>
                `记录门禁配置版本 ${version}`,
            saveGateConfigImpact: (currentVersion: string, version: string) =>
                `当前门禁配置 ${currentVersion} 会被版本 ${version} 替换；历史门禁结果保留其记录的配置版本。`,
            rollbackGateConfigSummary: (version: string) =>
                `将门禁配置回滚到版本 ${version}`,
            rollbackGateConfigImpact:
                '当前门禁配置会回到所选历史版本；历史记录和已记录的门禁结果不会被重写。',
            createBatchJobSummary: (count: number) =>
                `为 ${count} 个 Episode 创建批处理任务`,
            createBatchJobImpact:
                '批处理任务会根据已记录的预算和 GPU 准入进入排队或暂停状态；不会伪造执行器结果。',
            resumeBatchSummary: (jobId: string) => `恢复批处理任务 ${jobId}`,
            resumeBatchImpact:
                '未完成的 Episode 继续执行，已完成的条目跳过；避免重复计费。',
            continueBatchSummary: (jobId: string, estimate: number | null) =>
                `以已接受估算 ${estimate} 继续暂停的批处理任务 ${jobId}`,
            continueBatchImpact:
                '明确的已接受估算会写入审计，并在剩余 Episode 继续前进行校验。',
            cancelBatchSummary: (jobId: string) => `取消批处理任务 ${jobId}`,
            cancelBatchImpact:
                '批处理任务进入已取消终态，正在执行的结果会保留。',
            changeAuthorizationSummary: (grade: string) =>
                `将分级交付授权设为 ${grade}`,
            changeAuthorizationImpact:
                '只有管理员可以变更等级；变更前后等级都会写入服务端审计，并立即生效。',
            assemblePackageSummary: '根据已记录的必要成员组装交付包',
            assemblePackageImpact:
                '缺少必要成员时交付包会保持阻塞并返回 HTTP 409；组装完成后会记录清单摘要和服务端审计。',
        },
        generated: {
            noProject: '未选择项目，治理状态不可用',
            noEpisode: '未选择 Episode，该 Episode 的治理状态不可用',
            goldenMissing: '金标准状态不可用',
            batchMissing: '批处理任务不可用',
            noBatchJobs: '尚未记录批处理任务',
            reviewMissing: '审核治理状态不可用',
            deliveryMissing: '交付治理状态不可用',
            multimodalMissing: '多模态证据不可用',
            noReasonRecorded: '未记录原因',
            requestFailed: '请求失败',
            notRecordedLower: '未记录',
        },
        reasons: {
            'no golden corpus binding is recorded for this project':
                '该项目尚未绑定金标准语料库',
            'golden corpus is not frozen': '金标准语料库尚未冻结',
            'golden binding is missing corpus_id or version':
                '金标准绑定缺少 corpus_id 或 version',
            'golden corpus is unavailable': '金标准语料库不可用',
            'golden report is unavailable': '金标准验收报告不可用',
            'no golden acceptance report is recorded': '尚未记录金标准验收报告',
            'no formal golden acceptance report is recorded':
                '尚未记录正式金标准验收报告',
            'no batch jobs are recorded for this project':
                '该项目尚未记录批处理任务',
            'no batch jobs are recorded': '尚未记录批处理任务',
            'batch execution target is not configured':
                '批处理执行目标尚未配置',
            'graded authorization is not recorded for this project':
                '该项目尚未记录分级授权',
            'graded authorization is not recorded': '尚未记录分级授权',
            'required delivery members are missing': '缺少必需的交付成员',
            'no multimodal adapter binding is recorded':
                '尚未记录多模态适配器绑定',
            'no multimodal adapter binding': '没有多模态适配器绑定',
            'no multimodal alignment result is recorded for this episode':
                '该 Episode 尚未记录多模态对齐结果',
            'alignment thresholds are unavailable; success cannot be confirmed':
                '对齐阈值不可用，无法确认成功',
            'alignment result is unavailable': '对齐结果不可用',
            'no fidelity dimension is recorded for this project':
                '该项目尚未记录保真度维度',
            'no production MotionCore artifact is recorded':
                '尚未记录生产环境 MotionCore 产物',
            'no audit findings or evaluated quality results are recorded for this project':
                '该项目尚未记录审计发现或已评估的质量结果',
            'delivery package is blocked by missing members':
                '交付包因缺少成员而阻塞',
        } as Record<string, string>,
    },
} as const;

export type GovernanceCopy =
    | (typeof governanceCopy)['en']
    | (typeof governanceCopy)['zh'];

export function localizeGovernanceToken(
    copy: GovernanceCopy,
    value: string,
): string {
    const tokens = copy.tokens as Record<string, string>;
    return tokens[value] ?? value;
}

export function localizeGovernanceMetric(
    copy: GovernanceCopy,
    value: string,
): string {
    const metrics = copy.metricNames;
    return metrics[value] ?? value;
}

export function localizeGovernanceReason(
    copy: GovernanceCopy,
    reason: string,
): string {
    const reasons = copy.reasons;
    const exact = reasons[reason];
    if (exact) return exact;
    const prefix = 'delivery package is blocked by missing members: ';
    if (reason.startsWith(prefix)) {
        const tail = reason.slice(prefix.length);
        const mapped =
            reasons['delivery package is blocked by missing members'];
        return `${mapped}：${tail}`;
    }
    const finalConclusionPrefix = 'final_conclusion is required';
    if (reason.startsWith(finalConclusionPrefix)) return reason;
    return reason;
}

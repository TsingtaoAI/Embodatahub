export const qualityCopy = {
    en: {
        dense: {
            title: 'Dense annotation & long episodes',
            objectStatesTitle: 'Object states and target frames',
            denseLoadFailed: (error: string) =>
                `Failed to load dense annotation: ${error}`,
            retry: 'Retry',
            statusLabels: {
                object_states: 'object_states',
                target_frames: 'target_frames',
                multimodal_evidence: 'multimodal_evidence',
            },
            noDenseObject: 'No dense object state is recorded',
            noTimeline: 'No label timeline is recorded',
            windowsTitle: 'Long episode window plan and processing state',
            windowsLoadFailed: (error: string) =>
                `Failed to load label windows: ${error}`,
            windowPlanUnavailable: (reason: string) =>
                `Window plan unavailable: ${reason}`,
            noReasonRecorded: 'no reason recorded',
            noWindowPlan: 'No window plan is recorded',
            subgoalTitle: 'Subgoal report',
            subgoalLoadFailed: (error: string) =>
                `Failed to load subgoal report: ${error}`,
            subgoalUnavailable: (reason: string) =>
                `Subgoal report unavailable: ${reason}`,
            noSubgoal: 'No subgoal is recorded',
            noSubgoalReport: 'No subgoal report is recorded',
            columns: {
                object: 'Object',
                category: 'Category',
                transitions: 'Transitions',
                firstTargetFrame: 'First target frame',
                finalResultFrame: 'Final result frame',
                window: 'Window',
                frames: 'Frames',
                processing: 'Processing',
                attempt: 'Attempt',
                cost: 'Cost',
                costStatus: 'Cost status',
                subgoal: 'Subgoal',
                completion: 'Completion',
                evaluation: 'Evaluation',
                executionQuality: 'Execution quality',
                completionScore: 'Completion score',
                limitation: 'Limitation',
            },
            windowSummary: {
                planStatus: 'Plan status',
                reason: 'Reason',
                plannedWindows: 'Planned windows',
                episodeFrames: 'Episode frames',
                fps: 'FPS',
                windowOverlap: 'Window / overlap (s)',
                stitching: 'Stitching',
                recordedWindowCost: 'Recorded window cost',
                contiguous: 'contiguous',
                gaps: 'gaps',
                overlaps: 'overlaps',
                total: 'total',
            },
            frameUnavailable: 'frame unavailable',
            frame: (value: unknown) => `frame ${String(value)}`,
            none: 'none',
            subgoalSummary: {
                reportStatus: 'Report status',
                reason: 'Reason',
                totalSubgoals: 'Total subgoals',
                evaluatedSubgoals: 'Evaluated subgoals',
                unevaluatedSubgoals: 'Unevaluated subgoals',
                completionStatusCounts: 'Completion status counts',
                aggregateExecutionQuality: 'Aggregate execution quality',
                aggregateCompletion: 'Aggregate completion',
                resultsArtifact: 'Subgoal results artifact',
            },
        },
        checkRuns: {
            title: 'Deterministic checks and evidence',
            contradictionMessage: (
                stage: string,
                stored: string,
                expected: string,
            ) => `${stage}: aggregate ${stored}, expected ${expected}`,
            contradictionDescription: (counts: string, reasons: string) =>
                `Counts: ${counts}. Reasons: ${reasons || 'not recorded'}`,
            runTitle: (runId: string) => `Run ${runId}`,
            noReasonRecorded: 'No reason recorded',
            noChecks: 'No checks recorded',
            noEvents: 'No events recorded',
            noRuns: 'No check runs recorded',
            columns: {
                check: 'Check',
                status: 'Status',
                confidence: 'Confidence',
                reason: 'Reason',
                limitations: 'Limitations',
                event: 'Event',
                code: 'Code',
                severity: 'Severity',
                location: 'Location',
            },
            notRecorded: 'not recorded',
            noneRecorded: 'none recorded',
            detailsOnly: 'details only',
            unavailable: 'unavailable',
            frameLocation: (frame: number) => `frame ${frame}`,
            eventFallback: 'Event',
        },
        operator: {
            title: 'Annotation operators and MotionCore',
            registryTitle: 'Operator registry',
            columns: {
                operator: 'Operator',
                version: 'Version',
                active: 'Active',
                manifest: 'Manifest',
                capabilities: 'Capabilities',
                action: 'Action',
                signal: 'Signal',
                type: 'Type',
                derivation: 'Derivation',
                importEvidence: 'Import evidence',
                value: 'Value',
            },
            active: 'active',
            inactive: 'inactive',
            complete: 'complete',
            incomplete: 'incomplete',
            activate: 'Activate',
            deactivate: 'Deactivate',
            operatorModalTitle: (active: boolean) =>
                `${active ? 'Deactivate' : 'Activate'} operator version`,
            noOperators: 'No registered operators',
            manifestAria: 'Operator manifest JSON',
            registerManifest: 'Register operator manifest',
            manifestRegistered: 'Operator manifest registered.',
            operatorUpdated: (target: string) => `${target} updated.`,
            signalsTitle: 'MotionCore signals',
            signalImportHeading: (mode: string, count: number) =>
                `Episode import: ${mode} · ${count} signals`,
            mockBadge: 'mock · non-production',
            importAria: 'MotionCore signal import JSON',
            importButton: 'Import mc.* signals',
            importModalTitle: 'Confirm MotionCore signal import',
            importModalBody: (episode: string) =>
                `Import the provided signal values and lineage for episode ${episode}. Invalid or unregistered fields will be rejected by the API.`,
            signalsImported: 'MotionCore signals imported.',
            lineage: {
                remoteTask: 'Remote task',
                artifact: 'Artifact',
                provenanceRef: 'Provenance reference',
                provenanceSha: 'Provenance SHA-256',
            },
            items: {
                resolvedMode: 'Resolved mode',
                endpointAvailability: 'Endpoint availability',
                recordedSignalMode: 'Recorded signal mode',
                taskStatus: 'Task status / failure / cancellation',
                productionArchiveState: 'Production archive state',
            },
            endpointFlags: {
                endpointConfigured: 'endpoint configured',
                endpointNotConfigured: 'endpoint not configured',
                credentialConfigured: 'credential configured',
                credentialNotConfigured: 'credential not configured',
                protocolConfirmed: 'protocol confirmed',
                protocolUnconfirmed: 'protocol unconfirmed',
            },
            taskFailure: (kind: string) => ` failure=${kind}`,
            taskCancellation: (actor: string, reason: string) =>
                ` cancelled_by=${actor}:${reason}`,
            runtime: {
                checking: 'checking',
                noResponse: 'no runtime response',
                unavailable: (detail: string) =>
                    detail ? `unavailable: ${detail}` : 'unavailable',
                noTasks: 'no recorded tasks',
                motioncoreMember: (status: string, verified: boolean) =>
                    `${status} · motioncore member ${verified ? 'verified' : 'invalid'}`,
                noMotioncoreMember: (status: string) =>
                    `${status} · no motioncore member`,
            },
        },
        tokens: {
            recorded: 'recorded',
            unavailable: 'unavailable',
            not_recorded: 'not_recorded',
            not_evaluated: 'not_evaluated',
            confirmed: 'confirmed',
            completed: 'completed',
            pass: 'pass',
            achieved: 'achieved',
            pending: 'pending',
            indeterminate: 'indeterminate',
            partial: 'partial',
            blocked: 'blocked',
            failed: 'failed',
            failed_status: 'failed_status',
            available: 'available',
            contiguous: 'contiguous',
            true: 'true',
            false: 'false',
            yes: 'yes',
            no: 'no',
            mock: 'mock',
            production: 'production',
            active: 'active',
            inactive: 'inactive',
            complete: 'complete',
            incomplete: 'incomplete',
            checking: 'checking',
            server: 'server',
            'not configured': 'not configured',
            'not recorded': 'not recorded',
        },
        reasons: {
            'no label timeline is recorded for this episode':
                'no label timeline is recorded for this episode',
            'no reason recorded': 'no reason recorded',
            'dataset frame rate is unavailable':
                'dataset frame rate is unavailable',
            'transition evidence is unresolved':
                'transition evidence is unresolved',
            'final result frame was not captured':
                'final result frame was not captured',
            'no first target frame is recorded':
                'no first target frame is recorded',
            'no final result frame is recorded':
                'no final result frame is recorded',
            'window annotation failed validation':
                'window annotation failed validation',
            'one subgoal is not evaluated': 'one subgoal is not evaluated',
            'no window processing ledger is recorded for this episode':
                'no window processing ledger is recorded for this episode',
            protocol_unconfirmed: 'protocol_unconfirmed',
            'not configured': 'not configured',
            'completion requires every subgoal result':
                'completion requires every subgoal result',
            'derived from timeline': 'derived from timeline',
            'no explicit subgoal result is recorded':
                'no explicit subgoal result is recorded',
        },
    },
    zh: {
        dense: {
            title: '密集标注与长 episode',
            objectStatesTitle: '物体状态与目标帧',
            denseLoadFailed: (error: string) => `密集标注加载失败：${error}`,
            retry: '重试',
            statusLabels: {
                object_states: '物体状态',
                target_frames: '目标帧',
                multimodal_evidence: '多模态证据',
            },
            noDenseObject: '尚未记录密集物体状态',
            noTimeline: '尚未记录标注时间线',
            windowsTitle: '长 episode 窗口规划与处理状态',
            windowsLoadFailed: (error: string) => `标签窗口加载失败：${error}`,
            windowPlanUnavailable: (reason: string) =>
                `窗口规划不可用：${reason}`,
            noReasonRecorded: '未记录原因',
            noWindowPlan: '尚未记录窗口规划',
            subgoalTitle: '子目标报告',
            subgoalLoadFailed: (error: string) =>
                `子目标报告加载失败：${error}`,
            subgoalUnavailable: (reason: string) =>
                `子目标报告不可用：${reason}`,
            noSubgoal: '尚未记录子目标',
            noSubgoalReport: '尚未记录子目标报告',
            columns: {
                object: '物体',
                category: '类别',
                transitions: '状态迁移',
                firstTargetFrame: '首个目标帧',
                finalResultFrame: '最终结果帧',
                window: '窗口',
                frames: '帧范围',
                processing: '处理状态',
                attempt: '尝试次数',
                cost: '成本',
                costStatus: '成本状态',
                subgoal: '子目标',
                completion: '完成情况',
                evaluation: '评估',
                executionQuality: '执行质量',
                completionScore: '完成得分',
                limitation: '限制',
            },
            windowSummary: {
                planStatus: '规划状态',
                reason: '原因',
                plannedWindows: '规划窗口数',
                episodeFrames: '本集帧数',
                fps: '帧率',
                windowOverlap: '窗口 / 重叠（秒）',
                stitching: '拼接',
                recordedWindowCost: '已记录窗口成本',
                contiguous: '连续',
                gaps: '空档',
                overlaps: '重叠',
                total: '总计',
            },
            frameUnavailable: '帧不可用',
            frame: (value: unknown) => `第 ${String(value)} 帧`,
            none: '无',
            subgoalSummary: {
                reportStatus: '报告状态',
                reason: '原因',
                totalSubgoals: '子目标总数',
                evaluatedSubgoals: '已评估子目标',
                unevaluatedSubgoals: '未评估子目标',
                completionStatusCounts: '完成状态计数',
                aggregateExecutionQuality: '整体执行质量',
                aggregateCompletion: '整体完成情况',
                resultsArtifact: '子目标结果产物',
            },
        },
        checkRuns: {
            title: '确定性检查与证据',
            contradictionMessage: (
                stage: string,
                stored: string,
                expected: string,
            ) => `${stage}：聚合状态为 ${stored}，期望为 ${expected}`,
            contradictionDescription: (counts: string, reasons: string) =>
                `计数：${counts}。原因：${reasons || '未记录'}`,
            runTitle: (runId: string) => `运行 ${runId}`,
            noReasonRecorded: '未记录原因',
            noChecks: '尚未记录检查项',
            noEvents: '尚未记录事件',
            noRuns: '尚未记录检查运行',
            columns: {
                check: '检查项',
                status: '状态',
                confidence: '置信度',
                reason: '原因',
                limitations: '限制',
                event: '事件',
                code: '编码',
                severity: '严重级别',
                location: '位置',
            },
            notRecorded: '未记录',
            noneRecorded: '未记录',
            detailsOnly: '仅详情',
            unavailable: '不可用',
            frameLocation: (frame: number) => `第 ${frame} 帧`,
            eventFallback: '事件',
        },
        operator: {
            title: '标注算子与 MotionCore',
            registryTitle: '算子注册表',
            columns: {
                operator: '算子',
                version: '版本',
                active: '启用状态',
                manifest: '清单',
                capabilities: '能力',
                action: '操作',
                signal: '信号',
                type: '类型',
                derivation: '推导方式',
                importEvidence: '导入证据',
                value: '值',
            },
            active: '已启用',
            inactive: '已停用',
            complete: '完整',
            incomplete: '不完整',
            activate: '启用',
            deactivate: '停用',
            operatorModalTitle: (active: boolean) =>
                `${active ? '停用' : '启用'}算子版本`,
            noOperators: '尚未注册算子',
            manifestAria: '算子清单 JSON',
            registerManifest: '注册算子清单',
            manifestRegistered: '算子清单已注册。',
            operatorUpdated: (target: string) => `${target} 已更新。`,
            signalsTitle: 'MotionCore 信号',
            signalImportHeading: (mode: string, count: number) =>
                `本集导入：${mode} · ${count} 个信号`,
            mockBadge: '模拟 · 非生产',
            importAria: 'MotionCore 信号导入 JSON',
            importButton: '导入 mc.* 信号',
            importModalTitle: '确认导入 MotionCore 信号',
            importModalBody: (episode: string) =>
                `将为 episode ${episode} 导入提供的信号值与来源信息。无效或未注册的字段会被 API 拒绝。`,
            signalsImported: 'MotionCore 信号已导入。',
            lineage: {
                remoteTask: '远程任务',
                artifact: '产物',
                provenanceRef: '来源引用',
                provenanceSha: '来源 SHA-256',
            },
            items: {
                resolvedMode: '解析后的模式',
                endpointAvailability: '端点可用性',
                recordedSignalMode: '已记录信号模式',
                taskStatus: '任务状态 / 失败 / 取消',
                productionArchiveState: '生产归档状态',
            },
            endpointFlags: {
                endpointConfigured: '端点已配置',
                endpointNotConfigured: '端点未配置',
                credentialConfigured: '凭证已配置',
                credentialNotConfigured: '凭证未配置',
                protocolConfirmed: '协议已确认',
                protocolUnconfirmed: '协议未确认',
            },
            taskFailure: (kind: string) => ` 失败=${kind}`,
            taskCancellation: (actor: string, reason: string) =>
                ` 取消人=${actor}：${reason}`,
            runtime: {
                checking: '检查中',
                noResponse: '没有运行时响应',
                unavailable: (detail: string) =>
                    detail ? `不可用：${detail}` : '不可用',
                noTasks: '尚未记录任务',
                motioncoreMember: (status: string, verified: boolean) =>
                    `${status} · MotionCore 成员${verified ? '已验证' : '无效'}`,
                noMotioncoreMember: (status: string) =>
                    `${status} · 没有 MotionCore 成员`,
            },
        },
        tokens: {
            recorded: '已记录',
            unavailable: '不可用',
            not_recorded: '未记录',
            not_evaluated: '未评估',
            confirmed: '已确认',
            completed: '已完成',
            pass: '通过',
            achieved: '已达成',
            pending: '待处理',
            indeterminate: '不确定',
            partial: '部分完成',
            blocked: '已阻塞',
            failed: '失败',
            failed_status: '失败',
            available: '可用',
            contiguous: '连续',
            true: '是',
            false: '否',
            yes: '是',
            no: '否',
            mock: '模拟',
            production: '生产',
            active: '已启用',
            inactive: '已停用',
            complete: '完整',
            incomplete: '不完整',
            checking: '检查中',
            server: '服务端',
            'not configured': '未配置',
            'not recorded': '未记录',
        },
        reasons: {
            'no label timeline is recorded for this episode':
                '当前 episode 尚未记录标注时间线',
            'no reason recorded': '未记录原因',
            'dataset frame rate is unavailable': '数据集帧率不可用',
            'transition evidence is unresolved': '状态迁移证据尚未确定',
            'final result frame was not captured': '未捕获最终结果帧',
            'no first target frame is recorded': '尚未记录首个目标帧',
            'no final result frame is recorded': '尚未记录最终结果帧',
            'window annotation failed validation': '窗口标注未通过校验',
            'one subgoal is not evaluated': '有一个子目标未评估',
            'no window processing ledger is recorded for this episode':
                '当前 episode 尚未记录窗口处理记录',
            protocol_unconfirmed: '协议未确认',
            'not configured': '未配置',
            'completion requires every subgoal result':
                '完成情况需要每个子目标的结果',
            'derived from timeline': '由时间线推导',
            'no explicit subgoal result is recorded':
                '尚未记录明确的子目标结果',
        },
    },
} as const;

type QualityCopy = (typeof qualityCopy)['en'] | (typeof qualityCopy)['zh'];

function tokenMap(locale: 'en' | 'zh'): Record<string, string> {
    return (locale === 'zh'
        ? qualityCopy.zh.tokens
        : qualityCopy.en.tokens) as unknown as Record<string, string>;
}

export function localizeQualityToken(
    locale: 'en' | 'zh',
    value: string | null | undefined,
): string {
    if (typeof value !== 'string' || !value.trim()) {
        const fallback = locale === 'zh' ? '不可用' : 'unavailable';
        return fallback;
    }
    if (locale === 'en') return value;
    return tokenMap(locale)[value] ?? value;
}

export function localizeQualityReason(
    locale: 'en' | 'zh',
    reason: string | null | undefined,
): string {
    if (typeof reason !== 'string' || !reason.trim()) return '';
    if (locale === 'en') return reason;
    const reasons = qualityCopy.zh.reasons as unknown as Record<string, string>;
    const exact = reasons[reason];
    if (exact) return exact;
    const noTimelinePrefix = 'no label timeline is recorded for this episode';
    if (reason.startsWith(noTimelinePrefix)) {
        const tail = reason
            .slice(noTimelinePrefix.length)
            .replace(/^:\s*/, '')
            .replaceAll(/^['"]|['"]$/g, '');
        const match = /no label timeline for project (.+?) episode (\d+)/.exec(
            tail,
        );
        if (match) {
            return `${reasons[noTimelinePrefix]}：项目 ${match[1]} 的 episode ${match[2]} 没有标注时间线`;
        }
        return tail
            ? `${reasons[noTimelinePrefix]}：${tail}`
            : (reasons[noTimelinePrefix] ?? '');
    }
    return reason;
}

export function qualityTokens(
    copy: QualityCopy,
    value: string | null | undefined,
): string {
    const isZh = copy === (qualityCopy.zh as unknown);
    return localizeQualityToken(isZh ? 'zh' : 'en', value);
}

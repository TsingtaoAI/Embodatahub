<template>
    <Card size="small" class="governance-panels">
        <Space direction="vertical" size="middle" style="width: 100%">
            <Segmented
                v-model:value="activeSection"
                :options="sectionOptions"
                :aria-label="g.sectionAria"
            />
            <Card size="small" class="governance-section" :title="sectionLabel">
                <Space direction="vertical" size="small" style="width: 100%">
                    <Spin v-if="currentStatus === 'loading'" />
                    <Alert
                        v-if="currentStatus === 'error'"
                        type="error"
                        show-icon
                        :message="
                            g.messages.loadFailed(
                                sectionLabel,
                                currentError ?? '',
                            )
                        "
                    >
                        <template #action>
                            <Button size="small" @click="retrySection">{{
                                g.ui.retry
                            }}</Button>
                        </template>
                    </Alert>
                    <Alert
                        v-if="currentStatus === 'ready' && isBlocked"
                        type="warning"
                        show-icon
                        :message="g.messages.blocked(sectionLabel)"
                    />
                    <Table
                        :columns="columns"
                        :data-source="visibleRows"
                        :pagination="false"
                        size="small"
                        row-key="key"
                    >
                        <template #bodyCell="{ column, record }">
                            <template v-if="column.key === 'status'">
                                <Tag
                                    :color="
                                        statusColors[String(record.status)] ??
                                        'default'
                                    "
                                >
                                    {{ statusLabel(String(record.status)) }}
                                </Tag>
                                <span
                                    v-if="record.reason"
                                    class="governance-reason"
                                >
                                    {{ record.reason }}
                                </span>
                            </template>
                        </template>
                    </Table>
                    <Empty
                        v-if="currentStatus === 'ready' && !hasRecordedData"
                        :description="g.messages.noData(sectionLabel)"
                    />
                    <Alert
                        v-if="currentStatus === 'ready' && currentError"
                        type="error"
                        show-icon
                        :message="g.messages.refreshFailed(currentError)"
                    />
                    <template v-if="activeSection === 'golden'">
                        <p
                            v-if="goldenMetrics.length === 0"
                            class="governance-hint"
                        >
                            {{ g.ui.goldenNoMetric }}
                        </p>
                    </template>
                    <template v-if="activeSection === 'model'">
                        <Card
                            size="small"
                            :title="g.ui.gateConfiguration"
                            class="gate-config-panel"
                        >
                            <Space
                                direction="vertical"
                                size="small"
                                style="width: 100%"
                            >
                                <Alert
                                    v-if="gateConfigUnavailable"
                                    type="warning"
                                    show-icon
                                    :message="
                                        g.ui.gateConfigUnavailable(
                                            gateConfigReason,
                                        )
                                    "
                                />
                                <Descriptions
                                    v-if="gateConfigCurrent"
                                    bordered
                                    size="small"
                                    :column="1"
                                    :items="gateConfigItems"
                                />
                                <Empty
                                    v-else
                                    :description="g.ui.noGateConfigVersion"
                                />
                                <Table
                                    v-if="gateConfigHistory.length > 0"
                                    size="small"
                                    :pagination="false"
                                    :columns="gateConfigColumns"
                                    :data-source="gateConfigHistory"
                                    row-key="version"
                                />
                            </Space>
                            <Card
                                size="small"
                                :title="g.ui.sameBatchComparison"
                            >
                                <Space
                                    direction="vertical"
                                    size="small"
                                    style="width: 100%"
                                >
                                    <Input
                                        v-model:value="comparisonRunIdsText"
                                        :aria-label="g.ui.comparisonRunIds"
                                        :placeholder="g.ui.runIdPlaceholder"
                                    />
                                    <Button
                                        size="small"
                                        :loading="comparisonLoading"
                                        @click="loadComparison"
                                    >
                                        {{ g.ui.loadComparison }}
                                    </Button>
                                    <Button
                                        size="small"
                                        :disabled="busy"
                                        @click="runMultiModelAction"
                                    >
                                        {{ g.ui.runModelsOnSharedBatch }}
                                    </Button>
                                    <Alert
                                        v-if="comparisonError"
                                        type="error"
                                        :title="comparisonError"
                                    />
                                    <Descriptions
                                        v-if="comparisonResult"
                                        size="small"
                                        bordered
                                        :column="1"
                                        :items="comparisonSummaryItems"
                                    />
                                    <Table
                                        v-if="comparisonRows.length > 0"
                                        size="small"
                                        :pagination="false"
                                        :columns="comparisonColumns"
                                        :data-source="comparisonRows"
                                        row-key="key"
                                    />
                                    <Descriptions
                                        v-if="multiModelResult"
                                        size="small"
                                        bordered
                                        :column="1"
                                        :items="multiModelSummaryItems"
                                        :title="g.ui.multiModelExecution"
                                    />
                                    <Table
                                        v-if="multiModelRows.length > 0"
                                        size="small"
                                        :pagination="false"
                                        :columns="multiModelColumns"
                                        :data-source="multiModelRows"
                                        row-key="key"
                                    />
                                    <Table
                                        v-if="comparisonDifferences.length > 0"
                                        size="small"
                                        :pagination="false"
                                        :columns="comparisonDifferenceColumns"
                                        :data-source="comparisonDifferences"
                                        row-key="key"
                                    />
                                    <Alert
                                        v-if="
                                            comparisonResult &&
                                            !Array.isArray(
                                                comparisonResult.failures,
                                            )
                                        "
                                        type="warning"
                                        :title="g.ui.perModelFailureWarning"
                                    />
                                    <Alert
                                        v-if="
                                            comparisonResult &&
                                            comparisonRows.length === 0
                                        "
                                        type="warning"
                                        :title="g.ui.perModelVersionWarning"
                                    />
                                </Space>
                            </Card>
                        </Card>
                        <Card
                            size="small"
                            :title="g.ui.modelResultDiff"
                            class="model-diff-panel"
                        >
                            <Space
                                direction="vertical"
                                size="small"
                                style="width: 100%"
                            >
                                <div
                                    v-if="modelRuns.length === 0"
                                    class="governance-hint"
                                >
                                    {{ g.ui.noModelRunForDiff }}
                                </div>
                                <template v-else>
                                    <div class="governance-field diff-from">
                                        <span>{{ g.ui.fromRun }}</span>
                                        <RadioGroup
                                            v-model:value="diffFrom"
                                            :options="modelRunOptions"
                                            :aria-label="g.ui.diffFromRun"
                                        />
                                    </div>
                                    <div class="governance-field diff-to">
                                        <span>{{ g.ui.toRun }}</span>
                                        <RadioGroup
                                            v-model:value="diffTo"
                                            :options="modelRunOptions"
                                            :aria-label="g.ui.diffToRun"
                                        />
                                    </div>
                                    <Button
                                        size="small"
                                        :loading="diffLoading"
                                        :disabled="!diffFrom || !diffTo"
                                        @click="loadDiff"
                                    >
                                        {{ g.ui.viewDiff }}
                                    </Button>
                                    <Alert
                                        v-if="diffError"
                                        type="error"
                                        show-icon
                                        :message="
                                            g.messages.diffUnavailable(
                                                diffError,
                                            )
                                        "
                                    />
                                    <template v-if="diffResult">
                                        <Alert
                                            v-if="
                                                diffResult.status !== 'recorded'
                                            "
                                            type="warning"
                                            show-icon
                                            :message="
                                                g.messages.diffStatus(
                                                    diffResult.status,
                                                    diffResult.reason
                                                        ? ` — ${diffResult.reason}`
                                                        : '',
                                                )
                                            "
                                        />
                                        <Descriptions
                                            v-if="diffSourcesItems.length > 0"
                                            size="small"
                                            bordered
                                            :column="1"
                                            :items="diffSourcesItems"
                                            :title="g.ui.versionSources"
                                        />
                                        <p>
                                            {{ g.ui.added }}
                                            <Tag
                                                v-for="item in diffResult.added"
                                                :key="`added-${item}`"
                                                color="green"
                                            >
                                                {{ item }}
                                            </Tag>
                                            <span
                                                v-if="
                                                    diffResult.added.length ===
                                                    0
                                                "
                                                >{{ g.ui.none }}</span
                                            >
                                        </p>
                                        <p>
                                            {{ g.ui.removed }}
                                            <Tag
                                                v-for="item in diffResult.removed"
                                                :key="`removed-${item}`"
                                                color="red"
                                            >
                                                {{ item }}
                                            </Tag>
                                            <span
                                                v-if="
                                                    diffResult.removed
                                                        .length === 0
                                                "
                                                >{{ g.ui.none }}</span
                                            >
                                        </p>
                                        <p>
                                            {{ g.ui.unchanged }}
                                            <Tag
                                                v-for="item in diffResult.unchanged"
                                                :key="`unchanged-${item}`"
                                            >
                                                {{ item }}
                                            </Tag>
                                            <span
                                                v-if="
                                                    diffResult.unchanged
                                                        .length === 0
                                                "
                                                >{{ g.ui.none }}</span
                                            >
                                        </p>
                                        <Table
                                            v-if="diffResult.changed.length > 0"
                                            size="small"
                                            :pagination="false"
                                            :columns="diffColumns"
                                            :data-source="diffRows"
                                            row-key="key"
                                        />
                                        <p v-else class="governance-hint">
                                            {{ g.ui.noChangedItem }}
                                        </p>
                                    </template>
                                </template>
                            </Space>
                        </Card>
                    </template>
                    <template v-if="activeSection === 'review'">
                        <Table
                            v-if="reviewQueueItems.length > 0"
                            size="small"
                            :pagination="false"
                            :columns="queueColumns"
                            :data-source="reviewQueueItems"
                            row-key="item_id"
                        >
                            <template #title>{{
                                g.ui.reviewQueueItems
                            }}</template>
                        </Table>
                    </template>
                    <template v-if="activeSection === 'multimodal'">
                        <Descriptions
                            v-if="multimodalItems.length > 0"
                            bordered
                            size="small"
                            :column="1"
                            :items="multimodalItems"
                            :title="g.ui.multimodalEvidenceState"
                        />
                    </template>
                </Space>
            </Card>

            <Card
                v-if="actionSection"
                size="small"
                :title="actionTitle"
                class="governance-actions-card"
            >
                <Space direction="vertical" size="small" style="width: 100%">
                    <div class="governance-field">
                        <span>{{ g.ui.actionReason }}</span>
                        <Input
                            v-model:value="form.reason"
                            :aria-label="g.ui.actionReason"
                            :placeholder="g.ui.actionReasonPlaceholder"
                        />
                    </div>
                    <Alert
                        v-if="formError"
                        type="error"
                        show-icon
                        :message="formError"
                    />
                    <Alert
                        v-if="failedAction && !pendingConfirmation"
                        type="error"
                        show-icon
                        :message="g.messages.actionFailed(failedAction)"
                    />

                    <template v-if="activeSection === 'review'">
                        <Card size="small" :title="g.ui.arbitration">
                            <Space
                                direction="vertical"
                                size="small"
                                style="width: 100%"
                            >
                                <div class="governance-field">
                                    <span>{{ g.ui.reviewsJson }}</span>
                                    <TextArea
                                        v-model:value="form.arbitrationReviews"
                                        :aria-label="g.ui.arbitrationReviews"
                                        :rows="3"
                                        placeholder='[{"reviewer":"alice","conclusion":"approve","basis_event_ids":[],"at":"2026-01-01T00:00:00Z"}]'
                                    />
                                </div>
                                <Button
                                    size="small"
                                    :disabled="busy"
                                    @click="openArbitrationAction"
                                >
                                    {{ g.ui.openArbitration }}
                                </Button>
                                <div class="governance-field">
                                    <span>{{ g.ui.finalConclusion }}</span>
                                    <RadioGroup
                                        v-model:value="form.finalConclusion"
                                        :options="conclusionOptions"
                                        :aria-label="g.ui.finalConclusion"
                                    />
                                </div>
                                <Button
                                    size="small"
                                    :disabled="busy"
                                    @click="concludeArbitrationAction"
                                >
                                    {{ g.ui.concludeArbitration }}
                                </Button>
                            </Space>
                        </Card>
                        <Card size="small" :title="g.ui.manualReviewQueue">
                            <Space
                                direction="vertical"
                                size="small"
                                style="width: 100%"
                            >
                                <div class="governance-field">
                                    <span>{{ g.ui.selectionReason }}</span>
                                    <Input
                                        v-model:value="
                                            form.queueSelectionReason
                                        "
                                        :aria-label="g.ui.queueSelectionReason"
                                    />
                                </div>
                                <div class="governance-field">
                                    <span>{{ g.ui.assignee }}</span>
                                    <Input
                                        v-model:value="form.queueAssignee"
                                        :aria-label="g.ui.queueAssignee"
                                    />
                                </div>
                                <div class="governance-field">
                                    <span>{{ g.ui.itemIdOptional }}</span>
                                    <Input
                                        v-model:value="form.queueItemId"
                                        :aria-label="g.ui.queueItemId"
                                    />
                                </div>
                                <Button
                                    size="small"
                                    :disabled="busy"
                                    @click="createQueueItemAction"
                                >
                                    {{ g.ui.createQueueItem }}
                                </Button>
                                <div class="governance-field">
                                    <span>{{ g.ui.transitionItemId }}</span>
                                    <Input
                                        v-model:value="
                                            form.queueTransitionItemId
                                        "
                                        :aria-label="g.ui.transitionItemId"
                                    />
                                </div>
                                <div class="governance-field">
                                    <span>{{ g.ui.transitionStatus }}</span>
                                    <RadioGroup
                                        v-model:value="form.queueStatus"
                                        :options="queueStatusOptions"
                                        :aria-label="g.ui.transitionStatus"
                                    />
                                </div>
                                <Button
                                    size="small"
                                    :disabled="busy"
                                    @click="transitionQueueAction"
                                >
                                    {{ g.ui.transitionReviewItem }}
                                </Button>
                            </Space>
                        </Card>
                        <Card size="small" :title="g.ui.reviewSampling">
                            <Space
                                direction="vertical"
                                size="small"
                                style="width: 100%"
                            >
                                <div class="governance-field">
                                    <span>{{ g.ui.samplingVersion }}</span>
                                    <Input
                                        v-model:value="form.samplingVersion"
                                        :aria-label="g.ui.samplingVersion"
                                    />
                                </div>
                                <div class="governance-field">
                                    <span>{{ g.ui.samplingRatio }}</span>
                                    <Input
                                        v-model:value="form.samplingRatio"
                                        :aria-label="g.ui.samplingRatio"
                                    />
                                </div>
                                <div class="governance-field">
                                    <span>{{ g.ui.minimumSample }}</span>
                                    <Input
                                        v-model:value="
                                            form.samplingMinimumSample
                                        "
                                        :aria-label="g.ui.samplingMinimumSample"
                                    />
                                </div>
                                <div class="governance-field">
                                    <span>{{ g.ui.monthBoundaryDay }}</span>
                                    <Input
                                        v-model:value="form.samplingBoundaryDay"
                                        :aria-label="g.ui.samplingBoundaryDay"
                                    />
                                </div>
                                <Button
                                    size="small"
                                    :disabled="busy"
                                    @click="saveSamplingVersionAction"
                                >
                                    {{ g.ui.saveSamplingVersion }}
                                </Button>
                                <div class="governance-field">
                                    <span>{{
                                        g.ui.rollbackSamplingVersion
                                    }}</span>
                                    <Input
                                        v-model:value="
                                            form.samplingRollbackVersion
                                        "
                                        :aria-label="
                                            g.ui.rollbackSamplingVersion
                                        "
                                    />
                                </div>
                                <Button
                                    size="small"
                                    :disabled="busy"
                                    @click="rollbackSamplingAction"
                                >
                                    {{ g.ui.rollbackSampling }}
                                </Button>
                            </Space>
                        </Card>
                    </template>

                    <template v-if="activeSection === 'model'">
                        <Card size="small" :title="g.ui.gateConfigChanges">
                            <Space
                                direction="vertical"
                                size="small"
                                style="width: 100%"
                            >
                                <div class="governance-field">
                                    <span>{{ g.ui.newGateConfigVersion }}</span>
                                    <Input
                                        v-model:value="form.gateConfigVersion"
                                        :aria-label="g.ui.gateConfigVersion"
                                    />
                                </div>
                                <div class="governance-field">
                                    <span>{{ g.ui.thresholdsJson }}</span>
                                    <TextArea
                                        v-model:value="
                                            form.gateConfigThresholds
                                        "
                                        :aria-label="g.ui.gateConfigThresholds"
                                        :rows="2"
                                        placeholder='{"subgoal_agreement": 0.9}'
                                    />
                                </div>
                                <div class="governance-field">
                                    <span>{{
                                        g.ui.reviewTypesCommaSeparated
                                    }}</span>
                                    <Input
                                        v-model:value="
                                            form.gateConfigReviewTypes
                                        "
                                        :aria-label="g.ui.gateConfigReviewTypes"
                                    />
                                </div>
                                <Button
                                    size="small"
                                    :disabled="busy"
                                    @click="saveGateConfigAction"
                                >
                                    {{ g.ui.saveGateConfig }}
                                </Button>
                                <div class="governance-field">
                                    <span>{{
                                        g.ui.rollbackGateConfigVersion
                                    }}</span>
                                    <Input
                                        v-model:value="
                                            form.gateConfigRollbackVersion
                                        "
                                        :aria-label="
                                            g.ui.rollbackGateConfigVersion
                                        "
                                    />
                                </div>
                                <Button
                                    size="small"
                                    :disabled="busy"
                                    @click="rollbackGateConfigAction"
                                >
                                    {{ g.ui.rollbackGateConfig }}
                                </Button>
                            </Space>
                        </Card>
                        <Card size="small" :title="g.ui.modelLifecycleAndGate">
                            <Space
                                direction="vertical"
                                size="small"
                                style="width: 100%"
                            >
                                <div class="governance-field">
                                    <span>{{ g.ui.rerunSourceRun }}</span>
                                    <Input
                                        v-model:value="form.rerunSource"
                                        :aria-label="g.ui.rerunSourceRun"
                                    />
                                </div>
                                <Button
                                    size="small"
                                    :disabled="busy"
                                    @click="rerunModelAction"
                                >
                                    {{ g.ui.rerunVersion }}
                                </Button>
                                <Descriptions
                                    v-if="rerunResult"
                                    size="small"
                                    bordered
                                    :column="1"
                                    :items="rerunResultItems"
                                    :title="g.ui.recordedRerunResponse"
                                />
                                <Alert
                                    v-if="
                                        rerunResult &&
                                        String(
                                            asRecord(rerunResult.run)
                                                ?.cost_basis ?? '',
                                        ).includes('no execution cost')
                                    "
                                    type="warning"
                                    :title="g.ui.rerunNoCostWarning"
                                />
                                <div class="governance-field">
                                    <span>{{ g.ui.registerModel }}</span>
                                    <Input
                                        v-model:value="form.registerModel"
                                        :aria-label="g.ui.registerModel"
                                    />
                                </div>
                                <div class="governance-field">
                                    <span>{{ g.ui.registerVersion }}</span>
                                    <Input
                                        v-model:value="form.registerVersion"
                                        :aria-label="g.ui.registerVersion"
                                    />
                                </div>
                                <Button
                                    size="small"
                                    :disabled="busy"
                                    @click="registerModelAction"
                                >
                                    {{ g.ui.registerModelVersion }}
                                </Button>
                                <div class="governance-field">
                                    <span>{{ g.ui.deprecateModel }}</span>
                                    <Input
                                        v-model:value="form.modelId"
                                        :aria-label="g.ui.modelId"
                                    />
                                </div>
                                <div class="governance-field">
                                    <span>{{ g.ui.modelVersion }}</span>
                                    <Input
                                        v-model:value="form.modelVersion"
                                        :aria-label="g.ui.modelVersion"
                                    />
                                </div>
                                <Button
                                    size="small"
                                    :disabled="busy"
                                    @click="deprecateModelAction"
                                >
                                    {{ g.ui.deprecateVersion }}
                                </Button>
                                <Button
                                    size="small"
                                    :disabled="busy"
                                    @click="rollbackModelAction"
                                >
                                    {{ g.ui.rollbackModel }}
                                </Button>
                                <div class="governance-field">
                                    <span>{{ g.ui.baselineRun }}</span>
                                    <Input
                                        v-model:value="form.gateBaselineRun"
                                        :aria-label="g.ui.gateBaselineRun"
                                    />
                                </div>
                                <div class="governance-field">
                                    <span>{{ g.ui.candidateRun }}</span>
                                    <Input
                                        v-model:value="form.gateCandidateRun"
                                        :aria-label="g.ui.gateCandidateRun"
                                    />
                                </div>
                                <Button
                                    size="small"
                                    :disabled="busy"
                                    @click="evaluateGateAction"
                                >
                                    {{ g.ui.evaluateGate }}
                                </Button>
                            </Space>
                        </Card>
                    </template>

                    <template v-if="activeSection === 'batch'">
                        <Space
                            direction="vertical"
                            size="small"
                            style="width: 100%"
                        >
                            <Space>
                                <Button
                                    size="small"
                                    :loading="batchDetailLoading"
                                    @click="loadBatchDetail"
                                >
                                    {{ g.ui.loadBatchDetail }}
                                </Button>
                                <Button
                                    size="small"
                                    :disabled="!batchDetail"
                                    @click="loadBatchDetail"
                                >
                                    {{ g.ui.refreshProgress }}
                                </Button>
                            </Space>
                            <Alert
                                v-if="batchDetailError"
                                type="error"
                                :title="batchDetailError"
                            />
                            <div v-if="batchDetail" class="batch-progress">
                                <Progress
                                    :percent="batchProgressPercent"
                                    size="small"
                                />
                                <span>{{ batchProgressText }}</span>
                            </div>
                            <Descriptions
                                v-if="batchDetail"
                                size="small"
                                bordered
                                :column="1"
                                :items="batchDetailItems"
                            />
                            <Table
                                v-if="batchRecords.length > 0"
                                size="small"
                                :pagination="false"
                                :columns="batchRecordColumns"
                                :data-source="batchRecords"
                                row-key="key"
                            />
                        </Space>
                        <div class="governance-field">
                            <span>{{ g.ui.batchJobId }}</span>
                            <Input
                                v-model:value="form.batchJobId"
                                :aria-label="g.ui.batchJobId"
                            />
                        </div>
                        <div class="governance-field">
                            <span>{{ g.ui.batchEpisodeIds }}</span>
                            <Input
                                v-model:value="form.batchEpisodeIds"
                                :aria-label="g.ui.batchEpisodeIds"
                            />
                        </div>
                        <div class="governance-field">
                            <span>{{ g.ui.batchConfigVersion }}</span>
                            <Input
                                v-model:value="form.batchConfigVersion"
                                :aria-label="g.ui.batchConfigVersion"
                            />
                        </div>
                        <div class="governance-field">
                            <span>{{ g.ui.acceptedEstimate }}</span>
                            <Input
                                v-model:value="form.batchAcceptedEstimate"
                                :aria-label="g.ui.batchAcceptedEstimate"
                            />
                        </div>
                        <Space wrap>
                            <Button
                                size="small"
                                :disabled="busy"
                                @click="createBatchJobAction"
                            >
                                {{ g.ui.createBatchJob }}
                            </Button>
                            <Button
                                size="small"
                                :disabled="busy"
                                @click="resumeBatchJobAction"
                            >
                                {{ g.ui.resumeBatch }}
                            </Button>
                            <Button
                                size="small"
                                :disabled="busy"
                                @click="continueBatchJobAction"
                            >
                                {{ g.ui.continueBatch }}
                            </Button>
                            <Button
                                size="small"
                                danger
                                :disabled="busy"
                                @click="cancelBatchJobAction"
                            >
                                {{ g.ui.cancelBatch }}
                            </Button>
                        </Space>
                    </template>

                    <template v-if="activeSection === 'delivery'">
                        <div class="governance-field">
                            <span>{{ g.ui.authorizationGrade }}</span>
                            <RadioGroup
                                v-model:value="form.deliveryGrade"
                                :options="gradeOptions"
                                :aria-label="g.ui.authorizationGrade"
                            />
                        </div>
                        <Space wrap>
                            <Button
                                size="small"
                                :disabled="busy"
                                @click="changeAuthorizationAction"
                            >
                                {{ g.ui.changeAuthorization }}
                            </Button>
                            <Button
                                size="small"
                                :disabled="busy"
                                @click="assemblePackageAction"
                            >
                                {{ g.ui.assemblePackage }}
                            </Button>
                        </Space>
                    </template>
                </Space>
            </Card>

            <Table
                v-if="audits.length > 0"
                :columns="auditColumns"
                :data-source="audits"
                :pagination="false"
                size="small"
                row-key="auditKey"
                class="governance-audits"
            >
                <template #title>{{ g.ui.serverAudit }}</template>
            </Table>
        </Space>

        <Modal
            :open="pendingConfirmation !== null"
            :title="confirmTitle"
            :ok-text="confirmText ?? g.ui.confirm"
            :cancel-text="cancelText ?? g.ui.cancel"
            :confirm-loading="submitting"
            :ok-button-props="{
                disabled: submitting || pendingConfirmation === null,
            }"
            :cancel-button-props="{ disabled: submitting }"
            @ok="confirmPending"
            @cancel="cancelConfirmation"
        >
            <Space
                v-if="pendingConfirmation"
                direction="vertical"
                size="small"
                style="width: 100%"
            >
                <p>
                    <strong>{{ g.ui.modalAction }}</strong>
                    {{ pendingConfirmation.action }}
                </p>
                <p>
                    <strong>{{ g.ui.modalTarget }}</strong>
                    {{ pendingConfirmation.target }}
                </p>
                <p>
                    <strong>{{ g.ui.modalSummary }}</strong>
                    {{ pendingConfirmation.summary }}
                </p>
                <p>
                    <strong>{{ g.ui.modalImpact }}</strong>
                    {{ pendingConfirmation.impact || g.ui.defaultImpact }}
                </p>
                <p v-if="pendingConfirmation.acceptedEstimate != null">
                    <strong>{{ g.ui.modalAcceptedEstimate }}</strong>
                    {{ pendingConfirmation.acceptedEstimate }}
                </p>
                <p v-if="pendingConfirmation.reason">
                    <strong>{{ g.ui.modalReason }}</strong>
                    {{ pendingConfirmation.reason }}
                </p>
                <Alert
                    v-if="failedAction"
                    type="error"
                    show-icon
                    :message="g.messages.actionFailed(failedAction)"
                />
            </Space>
        </Modal>
    </Card>
</template>

<script setup lang="ts">
import type { DescriptionsItemType } from 'antdv-next';
import {
    Alert,
    Button,
    Card,
    Descriptions,
    Empty,
    Input,
    Modal,
    Progress,
    RadioGroup,
    Segmented,
    Space,
    Spin,
    Table,
    Tag,
    TextArea,
} from 'antdv-next';
import { computed, nextTick, reactive, ref, watch } from 'vue';
import {
    assembleDeliveryPackage,
    buildWritePayload,
    cancelBatchJob,
    concludeArbitration,
    continueBatchJob,
    createBatchJob,
    createGateConfigVersion,
    createReviewQueueItem,
    createSamplingVersion,
    deprecateModelVersion,
    evaluateModelGate,
    gateConfigConfirmation,
    getBatchJob,
    getModelComparisons,
    getModelDiff,
    openArbitration,
    registerModelVersion,
    rerunModelVersion,
    resumeBatchJob,
    rollbackGateConfig,
    rollbackModel,
    rollbackSamplingConfig,
    runMultiModelBatch,
    transitionReviewQueueItem,
    updateDeliveryAuthorization,
} from '../../api/governance';
import {
    GOVERNANCE_SECTIONS,
    useGovernancePanels,
    type ConfirmationRequest,
    type GovernanceSection,
    type PanelRow,
} from '../../composables/useGovernancePanels';
import { translations, type Translation } from '../../i18n';
import { localizeGovernanceToken } from '../../i18n/governance';

const props = defineProps<{
    projectId: string | null;
    episodeIndex: number | null;
    confirmText?: string;
    cancelText?: string;
    copy?: Translation;
}>();

const copy = computed(() => props.copy ?? translations.en);
const g = computed(() => copy.value.governance);
const projectRef = computed(() => props.projectId);
const episodeRef = computed(() => props.episodeIndex);
const governance = useGovernancePanels(projectRef, episodeRef, copy);
const {
    sections,
    activeSection,
    pendingConfirmation,
    submitting,
    audits,
    failedAction,
    rows,
    loadSection,
    ensureSection,
    requestConfirmation,
    cancelConfirmation,
    confirm,
} = governance;

const sectionLabels = computed<Record<GovernanceSection, string>>(() => ({
    golden: g.value.sections.golden,
    model: g.value.sections.model,
    batch: g.value.sections.batch,
    review: g.value.sections.review,
    delivery: g.value.sections.delivery,
    multimodal: g.value.sections.multimodal,
}));

const statusColors: Record<string, string> = {
    recorded: 'green',
    not_recorded: 'default',
    unavailable: 'default',
    blocked: 'red',
    pending: 'blue',
    indeterminate: 'orange',
};

function statusLabel(status: string): string {
    return localizeGovernanceToken(g.value, status);
}

const conclusionOptions = computed(() => [
    { label: g.value.ui.concludeApprove, value: 'approve' },
    { label: g.value.ui.concludeReject, value: 'reject' },
]);
const queueStatusOptions = computed(() =>
    ['pending', 'in_review', 'completed', 'returned'].map((value) => ({
        label: localizeGovernanceToken(g.value, value),
        value,
    })),
);
const gradeOptions = computed(() => [
    { label: g.value.ui.gradeRealOnly, value: 'real_only' },
    { label: g.value.ui.gradeSyntheticOnly, value: 'synthetic_only' },
]);

const sectionOptions = computed(() =>
    GOVERNANCE_SECTIONS.map((key) => ({
        label: sectionLabels.value[key],
        value: key,
    })),
);

const columns = computed(() => [
    { title: g.value.columns.field, dataIndex: 'label', key: 'label' },
    { title: g.value.columns.value, dataIndex: 'value', key: 'value' },
    { title: g.value.columns.status, key: 'status' },
]);

const auditColumns = computed(() => [
    { title: g.value.columns.action, dataIndex: 'action', key: 'action' },
    { title: g.value.columns.target, dataIndex: 'target', key: 'target' },
    { title: g.value.columns.actor, dataIndex: 'actor', key: 'actor' },
    { title: g.value.columns.at, dataIndex: 'at', key: 'at' },
    { title: g.value.columns.reason, dataIndex: 'reason', key: 'reason' },
]);

const queueColumns = computed(() => [
    { title: g.value.columns.item, dataIndex: 'item_id', key: 'item_id' },
    { title: g.value.columns.status, dataIndex: 'status', key: 'status' },
    { title: g.value.columns.assignee, dataIndex: 'assignee', key: 'assignee' },
    {
        title: g.value.columns.selectionReason,
        dataIndex: 'selection_reason',
        key: 'selection_reason',
    },
]);

const gateConfigColumns = computed(() => [
    { title: g.value.columns.version, dataIndex: 'version', key: 'version' },
    {
        title: g.value.columns.thresholds,
        dataIndex: 'thresholdsText',
        key: 'thresholdsText',
    },
    {
        title: g.value.columns.reviewTypes,
        dataIndex: 'reviewTypesText',
        key: 'reviewTypesText',
    },
]);

const diffColumns = computed(() => [
    { title: g.value.columns.item, dataIndex: 'item_id', key: 'item_id' },
    { title: g.value.columns.field, dataIndex: 'field', key: 'field' },
    {
        title: g.value.columns.before,
        dataIndex: 'beforeText',
        key: 'beforeText',
    },
    { title: g.value.columns.after, dataIndex: 'afterText', key: 'afterText' },
    {
        title: g.value.columns.beforeEvidence,
        dataIndex: 'beforeEvidenceText',
        key: 'beforeEvidenceText',
    },
    {
        title: g.value.columns.afterEvidence,
        dataIndex: 'afterEvidenceText',
        key: 'afterEvidenceText',
    },
    {
        title: g.value.columns.beforeBinding,
        dataIndex: 'beforeBindingText',
        key: 'beforeBindingText',
    },
    {
        title: g.value.columns.afterBinding,
        dataIndex: 'afterBindingText',
        key: 'afterBindingText',
    },
]);

const form = reactive({
    reason: '',
    arbitrationReviews: '',
    finalConclusion: 'approve',
    queueItemId: '',
    queueSelectionReason: '',
    queueAssignee: '',
    queueTransitionItemId: '',
    queueStatus: 'in_review',
    samplingVersion: '',
    samplingRatio: '',
    samplingMinimumSample: '',
    samplingBoundaryDay: '',
    samplingRollbackVersion: '',
    rerunSource: '',
    registerModel: '',
    registerVersion: '',
    modelId: '',
    modelVersion: '',
    gateBaselineRun: '',
    gateCandidateRun: '',
    gateConfigVersion: '',
    gateConfigThresholds: '',
    gateConfigReviewTypes: '',
    gateConfigRollbackVersion: '',
    batchJobId: '',
    batchEpisodeIds: '',
    batchConfigVersion: '',
    batchAcceptedEstimate: '',
    deliveryGrade: 'real_only',
});
const formError = ref<string | null>(null);

const diffFrom = ref<string | null>(null);
const diffTo = ref<string | null>(null);
const diffLoading = ref(false);
const diffError = ref<string | null>(null);
const diffResult = ref<Awaited<ReturnType<typeof getModelDiff>> | null>(null);
const comparisonRunIdsText = ref('');
const comparisonLoading = ref(false);
const comparisonError = ref<string | null>(null);
const comparisonResult = ref<Record<string, unknown> | null>(null);
const multiModelResult = ref<Record<string, unknown> | null>(null);
const rerunResult = ref<Record<string, unknown> | null>(null);
const batchDetailLoading = ref(false);
const batchDetailError = ref<string | null>(null);
const batchDetail = ref<Record<string, unknown> | null>(null);

const batchRecords = computed(() => {
    const records = batchDetail.value?.records;
    return Array.isArray(records)
        ? records.map((item, index) => ({
              ...asRecord(item),
              key: `${String(asRecord(item)?.episode_id ?? 'episode')}-${index}`,
              cost: pretty(asRecord(item)?.cost_entry ?? asRecord(item)?.cost),
              error: pretty(
                  asRecord(item)?.error_context ?? asRecord(item)?.error,
              ),
          }))
        : [];
});
const batchProgressPercent = computed(() => {
    const total = Array.isArray(batchDetail.value?.episode_ids)
        ? batchDetail.value.episode_ids.length
        : 0;
    const completed = Array.isArray(batchDetail.value?.completed_episode_ids)
        ? batchDetail.value.completed_episode_ids.length
        : 0;
    return total === 0 ? 0 : Math.round((completed / total) * 100);
});
const batchProgressText = computed(() => {
    const total = Array.isArray(batchDetail.value?.episode_ids)
        ? batchDetail.value.episode_ids.length
        : 0;
    const completed = Array.isArray(batchDetail.value?.completed_episode_ids)
        ? batchDetail.value.completed_episode_ids.length
        : 0;
    const pending = Array.isArray(batchDetail.value?.pending_episode_ids)
        ? batchDetail.value.pending_episode_ids.length
        : 0;
    return g.value.messages.batchProgress(completed, total, pending);
});
const batchDetailItems = computed(() => {
    const job = asRecord(batchDetail.value?.job) ?? {};
    return [
        {
            key: 'job',
            label: g.value.batchDetail.job,
            content: textValue(batchDetail.value?.job_id ?? job.job_id),
        },
        {
            key: 'state',
            label: g.value.batchDetail.state,
            content: localizeGovernanceToken(
                g.value,
                textValue(job.status ?? batchDetail.value?.status),
            ),
        },
        {
            key: 'mode',
            label: g.value.batchDetail.executorMode,
            content: localizeGovernanceToken(
                g.value,
                textValue(
                    batchDetail.value?.executor_state ?? job.executor_mode,
                ),
            ),
        },
        {
            key: 'cost',
            label: g.value.batchDetail.costTotal,
            content: pretty(batchDetail.value?.cost_total),
        },
        {
            key: 'executor',
            label: g.value.batchDetail.executionBoundary,
            content: pretty(batchDetail.value?.execution_boundary),
        },
        {
            key: 'budget',
            label: g.value.batchDetail.budgetReason,
            content: pretty(batchDetail.value?.budget_pause),
        },
        {
            key: 'gpu',
            label: g.value.batchDetail.gpuAdmission,
            content: pretty(batchDetail.value?.gpu_decision),
        },
    ];
});
const batchRecordColumns = computed(() => [
    {
        title: g.value.columns.episode,
        dataIndex: 'episode_id',
        key: 'episode_id',
    },
    { title: g.value.columns.status, dataIndex: 'status', key: 'status' },
    {
        title: g.value.columns.mode,
        dataIndex: 'executor_mode',
        key: 'executor_mode',
    },
    { title: g.value.columns.attempts, dataIndex: 'attempt', key: 'attempt' },
    {
        title: g.value.columns.failureStage,
        dataIndex: 'failure_stage',
        key: 'failure_stage',
    },
    { title: g.value.columns.cost, dataIndex: 'cost', key: 'cost' },
    {
        title: g.value.columns.errorContext,
        dataIndex: 'error',
        key: 'error',
    },
]);
const rerunResultItems = computed(() =>
    Object.entries(rerunResult.value ?? {}).map(([key, value]) => ({
        key,
        label: key.replaceAll('_', ' '),
        content: pretty(value),
    })),
);
const comparisonRows = computed(() => {
    const bindings = asRecord(comparisonResult.value?.bindings) ?? {};
    const costs = asRecord(comparisonResult.value?.costs) ?? {};
    const runIds = Array.isArray(comparisonResult.value?.run_ids)
        ? comparisonResult.value.run_ids
        : [];
    return Object.entries(bindings).map(([label, value], index) => {
        const binding = asRecord(value) ?? {};
        return {
            key: label,
            model: textValue(binding.model, label),
            version: textValue(binding.model_version ?? binding.version),
            run_id: textValue(runIds[index]),
            cost: pretty(costs[label]),
        };
    });
});
const comparisonSummaryItems = computed(() => [
    {
        key: 'status',
        label: g.value.comparisonSummary.status,
        content: localizeGovernanceToken(
            g.value,
            textValue(comparisonResult.value?.status),
        ),
    },
    {
        key: 'agreement',
        label: g.value.comparisonSummary.agreement,
        content: pretty(comparisonResult.value?.agreement),
    },
    {
        key: 'compared',
        label: g.value.comparisonSummary.comparedItems,
        content: pretty(comparisonResult.value?.compared_items),
    },
    {
        key: 'differences',
        label: g.value.comparisonSummary.differences,
        content: pretty(comparisonResult.value?.difference_count),
    },
]);
const comparisonColumns = computed(() => [
    { title: g.value.columns.model, dataIndex: 'model', key: 'model' },
    { title: g.value.columns.version, dataIndex: 'version', key: 'version' },
    { title: g.value.columns.resultRun, dataIndex: 'run_id', key: 'run_id' },
    { title: g.value.columns.cost, dataIndex: 'cost', key: 'cost' },
]);
const comparisonDifferences = computed(() => {
    const differences = comparisonResult.value?.differences;
    return Array.isArray(differences)
        ? differences.map((item, index) => ({
              ...asRecord(item),
              key: `difference-${index}`,
          }))
        : [];
});
const comparisonDifferenceColumns = computed(() => [
    {
        title: g.value.columns.episodeOrItem,
        dataIndex: 'item_id',
        key: 'item_id',
    },
    { title: g.value.columns.field, dataIndex: 'field', key: 'field' },
    { title: g.value.columns.before, dataIndex: 'before', key: 'before' },
    { title: g.value.columns.after, dataIndex: 'after', key: 'after' },
]);
const multiModelRows = computed(() => {
    const results = multiModelResult.value?.model_results;
    return Array.isArray(results)
        ? results.map((item, index) => {
              const result = asRecord(item) ?? {};
              const binding = asRecord(result.binding) ?? {};
              return {
                  ...result,
                  key: `${textValue(result.source_run_id)}-${index}`,
                  run_id: textValue(
                      result.run_id,
                      g.value.generated.notRecordedLower,
                  ),
                  model: textValue(binding.model),
                  version: textValue(binding.model_version),
                  metrics: pretty(result.metrics),
                  errors: pretty(result.errors),
              };
          })
        : [];
});
const multiModelSummaryItems = computed(() => {
    const snapshot = asRecord(multiModelResult.value?.input_snapshot);
    return [
        {
            key: 'snapshot',
            label: g.value.multiModelSummary.snapshot,
            content: textValue(snapshot?.snapshot_id),
        },
        {
            key: 'episodes',
            label: g.value.multiModelSummary.episodes,
            content: pretty(snapshot?.episode_ids),
        },
        {
            key: 'comparison',
            label: g.value.multiModelSummary.comparison,
            content: pretty(multiModelResult.value?.comparison),
        },
    ];
});
const multiModelColumns = computed(() => [
    { title: g.value.columns.model, dataIndex: 'model', key: 'model' },
    { title: g.value.columns.version, dataIndex: 'version', key: 'version' },
    { title: g.value.columns.resultRun, dataIndex: 'run_id', key: 'run_id' },
    { title: g.value.columns.status, dataIndex: 'status', key: 'status' },
    { title: g.value.columns.metrics, dataIndex: 'metrics', key: 'metrics' },
    { title: g.value.columns.cost, dataIndex: 'cost', key: 'cost' },
    {
        title: g.value.columns.failureDetails,
        dataIndex: 'errors',
        key: 'errors',
    },
]);

const sectionLabel = computed(() => sectionLabels.value[activeSection.value]);
const currentState = computed(() => sections[activeSection.value]);
const currentStatus = computed(() => currentState.value.status);
const currentError = computed(() => currentState.value.error);
const currentData = computed(() => currentState.value.data);
const visibleRows = computed<PanelRow[]>(
    () => rows.value[activeSection.value] ?? [],
);
const isBlocked = computed(() =>
    visibleRows.value.some(
        (item) =>
            item.status === 'blocked' ||
            item.status === 'unavailable' ||
            item.status === 'indeterminate',
    ),
);
const hasRecordedData = computed(() =>
    visibleRows.value.some(
        (item) =>
            item.status !== 'unavailable' && item.status !== 'not_recorded',
    ),
);
const busy = computed(
    () => pendingConfirmation.value !== null || submitting.value,
);
const actionSection = computed(() =>
    ['review', 'model', 'batch', 'delivery'].includes(activeSection.value),
);
const actionTitle = computed(() => g.value.ui.actionsTitle(sectionLabel.value));
const confirmTitle = computed(() =>
    g.value.ui.confirmTitle(
        pendingConfirmation.value?.action ?? g.value.ui.confirmActionFallback,
    ),
);

function asRecord(value: unknown): Record<string, unknown> | null {
    return value !== null && typeof value === 'object' && !Array.isArray(value)
        ? (value as Record<string, unknown>)
        : null;
}

function unavailableText(): string {
    return localizeGovernanceToken(g.value, 'unavailable');
}

function pretty(value: unknown): string {
    if (value === null || value === undefined) return unavailableText();
    if (typeof value === 'string') return value;
    try {
        return JSON.stringify(value);
    } catch {
        return String(value);
    }
}

function textValue(value: unknown, fallback?: string): string {
    return typeof value === 'string' && value.trim()
        ? value
        : (fallback ?? unavailableText());
}

async function loadComparison() {
    const projectId = props.projectId;
    if (!projectId) return;
    const runIds = comparisonRunIdsText.value
        .split(',')
        .map((value) => value.trim())
        .filter(Boolean);
    comparisonLoading.value = true;
    comparisonError.value = null;
    try {
        comparisonResult.value = await getModelComparisons(projectId, runIds);
    } catch (error) {
        comparisonError.value =
            error instanceof Error ? error.message : String(error);
    } finally {
        comparisonLoading.value = false;
    }
}

async function loadBatchDetail() {
    const projectId = props.projectId;
    const jobId = form.batchJobId.trim();
    if (!projectId || !jobId) {
        batchDetailError.value = g.value.validation.batchDetailJobIdRequired;
        return;
    }
    batchDetailLoading.value = true;
    batchDetailError.value = null;
    try {
        batchDetail.value = await getBatchJob(projectId, jobId);
    } catch (error) {
        batchDetailError.value =
            error instanceof Error ? error.message : String(error);
        batchDetail.value = null;
    } finally {
        batchDetailLoading.value = false;
    }
}

const goldenMetrics = computed(() => {
    const golden = asRecord(asRecord(currentData.value)?.golden);
    return Array.isArray(golden?.metrics) ? golden.metrics : [];
});

const modelData = computed(() => asRecord(currentData.value) ?? {});
const modelRuns = computed<Array<Record<string, unknown>>>(() => {
    const runs = asRecord(modelData.value.runs)?.runs;
    return Array.isArray(runs)
        ? runs.filter(
              (item): item is Record<string, unknown> =>
                  asRecord(item) !== null,
          )
        : [];
});
const modelRunOptions = computed(() =>
    modelRuns.value.map((run) => ({
        label: textValue(run.run_id, g.value.ui.unknown),
        value: textValue(run.run_id, g.value.ui.unknown),
    })),
);

watch(
    modelRunOptions,
    (options) => {
        const values = options.map((option) => option.value);
        if (!diffFrom.value || !values.includes(diffFrom.value)) {
            diffFrom.value = values[0] ?? null;
        }
        if (!diffTo.value || !values.includes(diffTo.value)) {
            diffTo.value = values[1] ?? values[0] ?? null;
        }
    },
    { immediate: true },
);

const gateConfig = computed(() => asRecord(modelData.value.gateConfig));
const gateConfigCurrent = computed(() => asRecord(gateConfig.value?.current));
const gateConfigUnavailable = computed(
    () => gateConfig.value?.status === 'unavailable',
);
const gateConfigReason = computed(() =>
    textValue(gateConfig.value?.reason, g.value.generated.noReasonRecorded),
);
const gateConfigHistory = computed(() => {
    const history = gateConfig.value?.history;
    if (!Array.isArray(history)) return [];
    return history
        .filter(
            (entry): entry is Record<string, unknown> =>
                asRecord(entry) !== null,
        )
        .map((entry) => ({
            ...entry,
            thresholdsText: pretty(entry.thresholds),
            reviewTypesText: Array.isArray(entry.review_types)
                ? entry.review_types.join(', ')
                : pretty(entry.review_types),
        }));
});
const gateConfigItems = computed<DescriptionsItemType[]>(() => {
    const current = gateConfigCurrent.value;
    if (!current) return [];
    return [
        {
            key: 'status',
            label: g.value.columns.status,
            content: localizeGovernanceToken(
                g.value,
                textValue(gateConfig.value?.status),
            ),
        },
        {
            key: 'version',
            label: g.value.ui.currentVersion,
            content: textValue(current.version),
        },
        {
            key: 'thresholds',
            label: g.value.columns.thresholds,
            content: pretty(current.thresholds),
        },
        {
            key: 'review_types',
            label: g.value.columns.reviewTypes,
            content: Array.isArray(current.review_types)
                ? current.review_types.join(', ')
                : pretty(current.review_types),
        },
        {
            key: 'target',
            label: g.value.ui.confirmationTarget,
            content: textValue(gateConfig.value?.confirmation_target),
        },
    ];
});

const diffRows = computed(() => {
    const changed = diffResult.value?.changed ?? [];
    return changed.map((item, index) => {
        const record = asRecord(item) ?? {};
        return {
            key: `${pretty(record.item_id)}-${pretty(record.field)}-${index}`,
            item_id: pretty(record.item_id),
            field: pretty(record.field),
            beforeText: pretty(record.before),
            afterText: pretty(record.after),
            beforeEvidenceText: pretty(record.before_evidence),
            afterEvidenceText: pretty(record.after_evidence),
            beforeBindingText: pretty(record.before_binding),
            afterBindingText: pretty(record.after_binding),
        };
    });
});

const diffSourcesItems = computed<DescriptionsItemType[]>(() => {
    const sources = asRecord(diffResult.value?.version_sources);
    if (!sources) return [];
    const items: DescriptionsItemType[] = [];
    for (const side of ['from', 'to']) {
        const source = asRecord(sources[side]);
        if (!source) continue;
        items.push({
            key: `${side}-run`,
            label: side === 'from' ? g.value.ui.fromRun : g.value.ui.toRun,
            content: `${textValue(source.run_id)} · ${pretty(source.binding)}`,
        });
    }
    return items;
});

const reviewData = computed(() => asRecord(currentData.value) ?? {});
const reviewQueueItems = computed<Array<Record<string, unknown>>>(() => {
    const items = asRecord(reviewData.value.queue)?.items;
    return Array.isArray(items)
        ? items
              .filter(
                  (item): item is Record<string, unknown> =>
                      asRecord(item) !== null,
              )
              .map((item) => ({
                  ...item,
                  item_id: textValue(item.item_id ?? item.id),
              }))
        : [];
});

const multimodalItems = computed<DescriptionsItemType[]>(() => {
    const evidence = asRecord(asRecord(currentData.value)?.evidence);
    if (!evidence) return [];
    const adapter = asRecord(evidence.adapter);
    const thresholds = asRecord(evidence.thresholds);
    const alignment = asRecord(evidence.alignment);
    return [
        {
            key: 'status',
            label: g.value.ui.overallStatus,
            content: localizeGovernanceToken(
                g.value,
                textValue(evidence.status),
            ),
        },
        {
            key: 'adapter',
            label: g.value.rows.adapter,
            content: adapter
                ? `${localizeGovernanceToken(g.value, textValue(adapter.status))} · ${textValue(adapter.adapter_id)}@${textValue(adapter.version)}`
                : unavailableText(),
        },
        {
            key: 'thresholds',
            label: g.value.rows.thresholds,
            content: thresholds
                ? `${localizeGovernanceToken(g.value, textValue(thresholds.status))} · ${textValue(thresholds.version)}`
                : unavailableText(),
        },
        {
            key: 'alignment',
            label: g.value.ui.alignment,
            content: alignment
                ? localizeGovernanceToken(
                      g.value,
                      textValue(
                          alignment.status,
                          textValue(alignment.recorded_status),
                      ),
                  )
                : unavailableText(),
        },
        {
            key: 'decision',
            label: g.value.ui.contactSlip,
            content: g.value.messages.contactSlip(
                pretty(evidence.contact),
                pretty(evidence.slip),
            ),
        },
    ];
});

function retrySection(): void {
    void loadSection(activeSection.value);
}

async function confirmPending(): Promise<void> {
    await confirm();
}

async function loadDiff(): Promise<void> {
    if (!props.projectId || !diffFrom.value || !diffTo.value) return;
    diffLoading.value = true;
    diffError.value = null;
    diffResult.value = null;
    try {
        diffResult.value = await getModelDiff(
            props.projectId,
            diffFrom.value,
            diffTo.value,
        );
    } catch (error) {
        diffError.value =
            error instanceof Error ? error.message : String(error);
    } finally {
        diffLoading.value = false;
    }
}

function requireReason(): string | null {
    const reason = form.reason.trim();
    if (!reason) {
        formError.value = g.value.validation.reasonRequired;
        return null;
    }
    formError.value = null;
    return reason;
}

function failForm(message: string): void {
    formError.value = message;
}

function validNumber(
    value: string,
    field: string,
    integerOnly = false,
): number | null {
    const parsed = Number(value);
    if (!value.trim() || !Number.isFinite(parsed)) {
        failForm(g.value.validation.numberRequired(field));
        return null;
    }
    if (integerOnly && (!Number.isInteger(parsed) || parsed < 0)) {
        failForm(g.value.validation.nonNegativeInteger(field));
        return null;
    }
    return parsed;
}

function requestAction(
    request: Omit<ConfirmationRequest, 'execute'> & {
        execute: () => Promise<unknown>;
    },
): void {
    if (pendingConfirmation.value) return;
    requestConfirmation({ ...request, execute: async () => request.execute() });
}

function openArbitrationAction(): void {
    const reason = requireReason();
    if (!reason) return;
    const projectId = props.projectId;
    if (!projectId || props.episodeIndex === null) return;
    const episode = props.episodeIndex;
    const target = textValue(
        asRecord(reviewData.value.arbitration)?.confirmation_target,
        `${projectId}/episodes/${episode}/arbitration`,
    );
    let reviews: unknown;
    try {
        reviews = JSON.parse(form.arbitrationReviews);
    } catch {
        failForm(g.value.validation.arbitrationJson);
        return;
    }
    if (!Array.isArray(reviews)) {
        failForm(g.value.validation.arbitrationArray);
        return;
    }
    requestAction({
        action: 'open_arbitration',
        target,
        summary: g.value.confirmations.openArbitrationSummary,
        impact: g.value.confirmations.openArbitrationImpact,
        reason,
        refresh: ['review'],
        execute: () =>
            openArbitration(
                projectId,
                episode,
                buildWritePayload('open_arbitration', target, {
                    reason,
                    extra: { reviews },
                }),
            ),
    });
}

function concludeArbitrationAction(): void {
    const reason = requireReason();
    if (!reason) return;
    const projectId = props.projectId;
    if (!projectId || props.episodeIndex === null) return;
    const episode = props.episodeIndex;
    const target = textValue(
        asRecord(reviewData.value.arbitration)?.confirmation_target,
        `${projectId}/episodes/${episode}/arbitration`,
    );
    requestAction({
        action: 'conclude_arbitration',
        target,
        summary: g.value.confirmations.concludeArbitrationSummary(
            form.finalConclusion,
        ),
        impact: g.value.confirmations.concludeArbitrationImpact,
        reason,
        refresh: ['review'],
        execute: () =>
            concludeArbitration(
                projectId,
                episode,
                buildWritePayload('conclude_arbitration', target, {
                    reason,
                    extra: { final_conclusion: form.finalConclusion },
                }),
            ),
    });
}

function createQueueItemAction(): void {
    const reason = requireReason();
    if (!reason) return;
    const projectId = props.projectId;
    if (!projectId) return;
    const episode = props.episodeIndex ?? 0;
    const selectionReason = form.queueSelectionReason.trim();
    const assignee = form.queueAssignee.trim();
    if (!selectionReason) {
        failForm(g.value.validation.selectionReasonRequired);
        return;
    }
    if (!assignee) {
        failForm(g.value.validation.assigneeRequired);
        return;
    }
    const target = textValue(
        asRecord(reviewData.value.queue)?.confirmation_target,
        `${projectId}/review-queue`,
    );
    const extra: Record<string, unknown> = {
        episode_index: episode,
        selection_reason: selectionReason,
        assignee,
    };
    if (form.queueItemId.trim()) extra.item_id = form.queueItemId.trim();
    requestAction({
        action: 'create_review_queue_item',
        target,
        summary: g.value.confirmations.createQueueItemSummary(episode),
        impact: g.value.confirmations.createQueueItemImpact,
        reason,
        refresh: ['review'],
        execute: () =>
            createReviewQueueItem(
                projectId,
                buildWritePayload('create_review_queue_item', target, {
                    reason,
                    extra,
                }),
            ),
    });
}

function transitionQueueAction(): void {
    const reason = requireReason();
    if (!reason) return;
    const projectId = props.projectId;
    if (!projectId) return;
    const itemId = form.queueTransitionItemId.trim();
    if (!itemId) {
        failForm(g.value.validation.transitionItemRequired);
        return;
    }
    const target = `${projectId}/review-queue/${itemId}`;
    requestAction({
        action: 'transition_review_queue_item',
        target,
        summary: g.value.confirmations.transitionQueueSummary(
            itemId,
            form.queueStatus,
        ),
        impact: g.value.confirmations.transitionQueueImpact,
        reason,
        refresh: ['review'],
        execute: () =>
            transitionReviewQueueItem(
                projectId,
                itemId,
                buildWritePayload('transition_review_queue_item', target, {
                    reason,
                    extra: { status: form.queueStatus },
                }),
            ),
    });
}

function saveSamplingVersionAction(): void {
    const reason = requireReason();
    if (!reason) return;
    const projectId = props.projectId;
    if (!projectId) return;
    if (!form.samplingVersion.trim()) {
        failForm(g.value.validation.samplingVersionRequired);
        return;
    }
    const ratio = validNumber(
        form.samplingRatio,
        g.value.validation.fieldSamplingRatio,
    );
    if (ratio === null) return;
    const minimumSample = validNumber(
        form.samplingMinimumSample,
        g.value.validation.fieldMinimumSample,
        true,
    );
    if (minimumSample === null) return;
    const boundaryDay = validNumber(
        form.samplingBoundaryDay,
        g.value.validation.fieldMonthBoundaryDay,
        true,
    );
    if (boundaryDay === null) return;
    const target = textValue(
        asRecord(reviewData.value.sampling)?.confirmation_target,
        `${projectId}/review-sampling/config`,
    );
    requestAction({
        action: 'create_sampling_version',
        target,
        summary: g.value.confirmations.saveSamplingSummary(
            form.samplingVersion.trim(),
        ),
        impact: g.value.confirmations.saveSamplingImpact,
        reason,
        refresh: ['review'],
        execute: () =>
            createSamplingVersion(
                projectId,
                buildWritePayload('create_sampling_version', target, {
                    reason,
                    extra: {
                        version: form.samplingVersion.trim(),
                        ratio,
                        minimum_sample: minimumSample,
                        month_boundary_day: boundaryDay,
                    },
                }),
            ),
    });
}

function rollbackSamplingAction(): void {
    const reason = requireReason();
    if (!reason) return;
    const projectId = props.projectId;
    if (!projectId) return;
    const version = form.samplingRollbackVersion.trim();
    if (!version) {
        failForm(g.value.validation.rollbackSamplingRequired);
        return;
    }
    const target = textValue(
        asRecord(reviewData.value.sampling)?.confirmation_target,
        `${projectId}/review-sampling/config`,
    );
    requestAction({
        action: 'rollback_sampling_config',
        target,
        summary: g.value.confirmations.rollbackSamplingSummary(version),
        impact: g.value.confirmations.rollbackSamplingImpact,
        reason,
        refresh: ['review'],
        execute: () =>
            rollbackSamplingConfig(
                projectId,
                buildWritePayload('rollback_sampling_config', target, {
                    reason,
                    extra: { version },
                }),
            ),
    });
}

function rerunModelAction(): void {
    const reason = requireReason();
    if (!reason) return;
    const projectId = props.projectId;
    if (!projectId) return;
    const source = form.rerunSource.trim();
    if (!source) {
        failForm(g.value.validation.rerunSourceRequired);
        return;
    }
    const target = `${projectId}/model-governance/reruns`;
    requestAction({
        action: 'rerun_model_version',
        target,
        summary: g.value.confirmations.rerunModelSummary(source),
        impact: g.value.confirmations.rerunModelImpact,
        reason,
        refresh: ['model'],
        execute: async () => {
            const result = await rerunModelVersion(
                projectId,
                buildWritePayload('rerun_model_version', target, {
                    reason,
                    extra: { source_run_id: source },
                }),
            );
            rerunResult.value = result;
            return result;
        },
    });
}

function runMultiModelAction(): void {
    const reason = requireReason();
    if (!reason) return;
    const projectId = props.projectId;
    if (!projectId) return;
    const sourceRunIds = comparisonRunIdsText.value
        .split(',')
        .map((value) => value.trim())
        .filter(Boolean);
    if (sourceRunIds.length < 2) {
        failForm(g.value.validation.multiModelRunsRequired);
        return;
    }
    const target = `${projectId}/model-governance/multi-model-runs`;
    requestAction({
        action: 'run_multi_model_batch',
        target,
        summary: g.value.confirmations.runMultiModelSummary(
            sourceRunIds.length,
        ),
        impact: g.value.confirmations.runMultiModelImpact,
        reason,
        refresh: ['model'],
        execute: async () => {
            const result = await runMultiModelBatch(
                projectId,
                buildWritePayload('run_multi_model_batch', target, {
                    reason,
                    extra: { source_run_ids: sourceRunIds },
                }),
            );
            multiModelResult.value = result;
            return result;
        },
    });
}

function registerModelAction(): void {
    const reason = requireReason();
    if (!reason) return;
    const projectId = props.projectId;
    if (!projectId) return;
    const model = form.registerModel.trim();
    const version = form.registerVersion.trim();
    if (!model || !version) {
        failForm(g.value.validation.modelVersionRequired);
        return;
    }
    const target = `${projectId}/model-governance/models`;
    requestAction({
        action: 'register_model_version',
        target,
        summary: g.value.confirmations.registerModelSummary(model, version),
        impact: g.value.confirmations.registerModelImpact,
        reason,
        refresh: ['model'],
        execute: () =>
            registerModelVersion(
                projectId,
                buildWritePayload('register_model_version', target, {
                    reason,
                    extra: { model, version },
                }),
            ),
    });
}

function deprecateModelAction(): void {
    const reason = requireReason();
    if (!reason) return;
    const projectId = props.projectId;
    if (!projectId) return;
    const model = form.modelId.trim();
    const version = form.modelVersion.trim();
    if (!model || !version) {
        failForm(g.value.validation.modelVersionRequired);
        return;
    }
    const target = `${projectId}/model-governance/models/${model}/versions/${version}`;
    requestAction({
        action: 'deprecate_model_version',
        target,
        summary: g.value.confirmations.deprecateModelSummary(model, version),
        impact: g.value.confirmations.deprecateModelImpact,
        reason,
        refresh: ['model'],
        execute: () =>
            deprecateModelVersion(
                projectId,
                model,
                version,
                buildWritePayload('deprecate_model_version', target, {
                    reason,
                }),
            ),
    });
}

function rollbackModelAction(): void {
    const reason = requireReason();
    if (!reason) return;
    const projectId = props.projectId;
    if (!projectId) return;
    const model = form.modelId.trim();
    const version = form.modelVersion.trim();
    if (!model || !version) {
        failForm(g.value.validation.modelVersionRequired);
        return;
    }
    const target = `${projectId}/model-governance/models/${model}`;
    requestAction({
        action: 'rollback_model_version',
        target,
        summary: g.value.confirmations.rollbackModelSummary(model, version),
        impact: g.value.confirmations.rollbackModelImpact,
        reason,
        refresh: ['model'],
        execute: () =>
            rollbackModel(
                projectId,
                model,
                buildWritePayload('rollback_model_version', target, {
                    reason,
                    extra: { version },
                }),
            ),
    });
}

function evaluateGateAction(): void {
    const reason = requireReason();
    if (!reason) return;
    const projectId = props.projectId;
    if (!projectId) return;
    const baseline = form.gateBaselineRun.trim();
    const candidate = form.gateCandidateRun.trim();
    if (!baseline || !candidate) {
        failForm(g.value.validation.baselineCandidateRequired);
        return;
    }
    const target = `${projectId}/model-governance/gate`;
    requestAction({
        action: 'evaluate_regression_gate',
        target,
        summary: g.value.confirmations.evaluateGateSummary(baseline, candidate),
        impact: g.value.confirmations.evaluateGateImpact,
        reason,
        refresh: ['model'],
        execute: () =>
            evaluateModelGate(
                projectId,
                buildWritePayload('evaluate_regression_gate', target, {
                    reason,
                    extra: {
                        baseline_run_id: baseline,
                        candidate_run_id: candidate,
                    },
                }),
            ),
    });
}

function saveGateConfigAction(): void {
    const reason = requireReason();
    if (!reason) return;
    const projectId = props.projectId;
    if (!projectId) return;
    const version = form.gateConfigVersion.trim();
    if (!version) {
        failForm(g.value.validation.gateConfigVersionRequired);
        return;
    }
    let thresholds: unknown;
    try {
        thresholds = JSON.parse(form.gateConfigThresholds);
    } catch {
        failForm(g.value.validation.thresholdsJson);
        return;
    }
    if (
        !asRecord(thresholds) ||
        Object.keys(asRecord(thresholds) ?? {}).length === 0
    ) {
        failForm(g.value.validation.thresholdsObject);
        return;
    }
    const reviewTypes = form.gateConfigReviewTypes
        .split(',')
        .map((item) => item.trim())
        .filter(Boolean);
    if (reviewTypes.length === 0) {
        failForm(g.value.validation.reviewTypesRequired);
        return;
    }
    const target = textValue(
        gateConfig.value?.confirmation_target,
        `${projectId}/model-governance/gate-config`,
    );
    const currentVersion = textValue(
        gateConfigCurrent.value?.version,
        localizeGovernanceToken(g.value, 'not_recorded'),
    );
    requestAction({
        action: 'gate_config_update',
        target,
        summary: g.value.confirmations.saveGateConfigSummary(version),
        impact: g.value.confirmations.saveGateConfigImpact(
            currentVersion,
            version,
        ),
        reason,
        refresh: ['model'],
        execute: () =>
            createGateConfigVersion(projectId, {
                ...buildWritePayload('gate_config_update', target, {
                    reason,
                    extra: { version, thresholds, review_types: reviewTypes },
                }),
            }),
    });
}

function rollbackGateConfigAction(): void {
    const reason = requireReason();
    if (!reason) return;
    const projectId = props.projectId;
    if (!projectId) return;
    const version = form.gateConfigRollbackVersion.trim();
    if (!version) {
        failForm(g.value.validation.rollbackGateConfigRequired);
        return;
    }
    const target = textValue(
        gateConfig.value?.confirmation_target,
        `${projectId}/model-governance/gate-config`,
    );
    requestAction({
        action: 'gate_config_rollback',
        target,
        summary: g.value.confirmations.rollbackGateConfigSummary(version),
        impact: g.value.confirmations.rollbackGateConfigImpact,
        reason,
        refresh: ['model'],
        execute: () =>
            rollbackGateConfig(projectId, {
                reason,
                confirmation: gateConfigConfirmation(
                    'gate_config_rollback',
                    target,
                ),
                version,
            }),
    });
}

function batchCollectionTarget(): string {
    return textValue(
        asRecord(currentData.value)?.jobs
            ? asRecord(asRecord(currentData.value)?.jobs)?.confirmation_target
            : undefined,
        `${props.projectId}/batch-jobs`,
    );
}

function createBatchJobAction(): void {
    const reason = requireReason();
    if (!reason) return;
    const projectId = props.projectId;
    if (!projectId) return;
    const episodeIds = form.batchEpisodeIds
        .split(',')
        .map((item) => item.trim())
        .filter(Boolean);
    if (episodeIds.length === 0) {
        failForm(g.value.validation.episodeIdsRequired);
        return;
    }
    const configVersion = form.batchConfigVersion.trim();
    if (!configVersion) {
        failForm(g.value.validation.batchConfigVersionRequired);
        return;
    }
    const target = batchCollectionTarget();
    const extra: Record<string, unknown> = {
        episode_ids: episodeIds,
        config_version: configVersion,
    };
    if (form.batchJobId.trim()) extra.job_id = form.batchJobId.trim();
    requestAction({
        action: 'create_batch_job',
        target,
        summary: g.value.confirmations.createBatchJobSummary(episodeIds.length),
        impact: g.value.confirmations.createBatchJobImpact,
        reason,
        refresh: ['batch'],
        execute: () =>
            createBatchJob(
                projectId,
                buildWritePayload('create_batch_job', target, {
                    reason,
                    extra,
                }),
            ),
    });
}

function batchJobTarget(_action: string): string | null {
    const jobId = form.batchJobId.trim();
    if (!jobId) {
        failForm(g.value.validation.batchJobIdRequired);
        return null;
    }
    return `${props.projectId}/batch-jobs/${jobId}`;
}

function resumeBatchJobAction(): void {
    const reason = requireReason();
    if (!reason) return;
    const projectId = props.projectId;
    if (!projectId) return;
    const target = batchJobTarget('resume_batch_job');
    if (!target) return;
    requestAction({
        action: 'resume_batch_job',
        target,
        summary: g.value.confirmations.resumeBatchSummary(
            form.batchJobId.trim(),
        ),
        impact: g.value.confirmations.resumeBatchImpact,
        reason,
        refresh: ['batch'],
        execute: () =>
            resumeBatchJob(
                projectId,
                form.batchJobId.trim(),
                buildWritePayload('resume_batch_job', target, { reason }),
            ),
    });
}

function continueBatchJobAction(): void {
    const reason = requireReason();
    if (!reason) return;
    const projectId = props.projectId;
    if (!projectId) return;
    const target = batchJobTarget('continue_batch_job');
    if (!target) return;
    let estimate: number | null = null;
    if (form.batchAcceptedEstimate.trim()) {
        estimate = validNumber(
            form.batchAcceptedEstimate,
            g.value.validation.fieldAcceptedEstimate,
        );
        if (estimate === null) return;
    }
    if (estimate === null) {
        failForm(g.value.validation.acceptedEstimateRequired);
        return;
    }
    requestAction({
        action: 'continue_batch_job',
        target,
        summary: g.value.confirmations.continueBatchSummary(
            form.batchJobId.trim(),
            estimate,
        ),
        impact: g.value.confirmations.continueBatchImpact,
        reason,
        acceptedEstimate: estimate,
        refresh: ['batch'],
        execute: () =>
            continueBatchJob(
                projectId,
                form.batchJobId.trim(),
                buildWritePayload('continue_batch_job', target, {
                    reason,
                    acceptedEstimate: estimate,
                }),
            ),
    });
}

function cancelBatchJobAction(): void {
    const reason = requireReason();
    if (!reason) return;
    const projectId = props.projectId;
    if (!projectId) return;
    const target = batchJobTarget('cancel_batch_job');
    if (!target) return;
    requestAction({
        action: 'cancel_batch_job',
        target,
        summary: g.value.confirmations.cancelBatchSummary(
            form.batchJobId.trim(),
        ),
        impact: g.value.confirmations.cancelBatchImpact,
        reason,
        refresh: ['batch'],
        execute: () =>
            cancelBatchJob(
                projectId,
                form.batchJobId.trim(),
                buildWritePayload('cancel_batch_job', target, { reason }),
            ),
    });
}

function changeAuthorizationAction(): void {
    const reason = requireReason();
    if (!reason) return;
    const projectId = props.projectId;
    if (!projectId) return;
    const delivery = asRecord(currentData.value) ?? {};
    const target = textValue(
        asRecord(delivery.authorization)?.confirmation_target,
        `${projectId}/delivery/authorization`,
    );
    requestAction({
        action: 'change_delivery_authorization',
        target,
        summary: g.value.confirmations.changeAuthorizationSummary(
            form.deliveryGrade,
        ),
        impact: g.value.confirmations.changeAuthorizationImpact,
        reason,
        refresh: ['delivery'],
        execute: () =>
            updateDeliveryAuthorization(projectId, {
                ...buildWritePayload('change_delivery_authorization', target, {
                    reason,
                    extra: { grade: form.deliveryGrade },
                }),
                grade: form.deliveryGrade,
            }),
    });
}

function assemblePackageAction(): void {
    const reason = requireReason();
    if (!reason) return;
    const projectId = props.projectId;
    if (!projectId) return;
    const delivery = asRecord(currentData.value) ?? {};
    const target = textValue(
        asRecord(delivery.package)?.confirmation_target,
        `${projectId}/delivery/package`,
    );
    requestAction({
        action: 'assemble_delivery_package',
        target,
        summary: g.value.confirmations.assemblePackageSummary,
        impact: g.value.confirmations.assemblePackageImpact,
        reason,
        refresh: ['delivery'],
        execute: () =>
            assembleDeliveryPackage(
                projectId,
                buildWritePayload('assemble_delivery_package', target, {
                    reason,
                }),
            ),
    });
}

watch(
    [() => props.projectId, () => props.episodeIndex],
    async () => {
        await nextTick();
        await loadSection(activeSection.value);
    },
    { immediate: true },
);

watch(activeSection, (section) => {
    void ensureSection(section);
});
</script>

<style scoped>
.governance-reason {
    margin-left: 8px;
    color: #64748b;
    font-size: 12px;
}
.governance-field {
    display: grid;
    gap: 4px;
}
.governance-hint {
    color: #64748b;
}
</style>

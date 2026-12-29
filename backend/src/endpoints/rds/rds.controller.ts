import { ApiOkResponse, OutputDto } from '@/decorators';
import { AuthenticatedRequest } from '@/endpoints/auth/auth.types';
import { AdminOnly, LoggedIn } from '@/endpoints/auth/roles.decorator';
import { ProjectGuardService } from '@/services/project-guard.service';
import {
    Body,
    Controller,
    Delete,
    ForbiddenException,
    Get,
    Headers,
    Param,
    Patch,
    Post,
    Query,
    Req,
    StreamableFile,
} from '@nestjs/common';
import {
    CollectionTaskInitializationResponseDto,
    CollectionTaskArchiveMissionResponseDto,
    CollectionTaskContextResponseDto,
    CollectionTaskSummaryDto,
    CollectionUploadProgressDto,
    CollectionUploadProgressResponseDto,
    CollectionUploadSessionResponseDto,
    CreateRdsDatasetDto,
    CreateRdsFilterResultDto,
    EnsureCollectionArchiveMissionDto,
    FinalizeCollectionTaskDto,
    InitializeCollectionTaskDto,
    RdsCleaningSummaryDto,
    RdsDatasetDto,
    RdsDatasetSummaryDto,
    RdsFilterResultDto,
    SaveRdsResultsDto,
    SetRdsAuthorizationGradeDto,
} from '@rslstudio/api-dto';
import { AccessGroupRights } from '@rslstudio/shared';
import {
    RdsArchiveBundleSummary,
    RdsDatasetProvenanceResult,
    RdsProjectCostReport,
    RdsService,
} from './rds.service';

@Controller('rds')
export class RdsController {
    constructor(
        private readonly rdsService: RdsService,
        private readonly projectGuardService: ProjectGuardService,
    ) {}

    @Post('collection-tasks')
    @LoggedIn()
    @ApiOkResponse({
        description: '创建 Project、Mission、CollectionTask 和 Draft Dataset',
        type: CollectionTaskInitializationResponseDto,
    })
    async initializeCollectionTask(
        @Body() dto: InitializeCollectionTaskDto,
        @Headers('idempotency-key') requestKey: string,
        @Req() request: AuthenticatedRequest,
    ): Promise<CollectionTaskInitializationResponseDto> {
        const user = request.user.user;
        if (dto.projectUuid) {
            if (
                !(await this.projectGuardService.canAccessProject(
                    user,
                    dto.projectUuid,
                    AccessGroupRights.WRITE,
                ))
            ) {
                throw new ForbiddenException(
                    'User cannot create tasks in this project',
                );
            }
        } else if (!(await this.projectGuardService.canCreate(user))) {
            throw new ForbiddenException('User cannot create projects');
        }
        return this.rdsService.initializeCollectionTask(dto, requestKey, user);
    }

    @Post('collection-tasks/:taskUuid/upload-session')
    @LoggedIn()
    @ApiOkResponse({
        description: '创建或恢复可续传的对象存储上传会话',
        type: CollectionUploadSessionResponseDto,
    })
    async createCollectionUploadSession(
        @Param('taskUuid') taskUuid: string,
        @Req() request: AuthenticatedRequest,
    ): Promise<CollectionUploadSessionResponseDto> {
        await this.assertCollectionTaskWriteAccess(taskUuid, request);
        return this.rdsService.createCollectionUploadSession(
            taskUuid,
            request.user.user,
        );
    }

    @Patch('collection-tasks/:taskUuid/upload-progress')
    @LoggedIn()
    @ApiOkResponse({
        description: '记录上传文件的分块进度',
        type: CollectionUploadProgressResponseDto,
    })
    async recordCollectionUploadProgress(
        @Param('taskUuid') taskUuid: string,
        @Body() dto: CollectionUploadProgressDto,
        @Req() request: AuthenticatedRequest,
    ): Promise<{ progress: number; status: string }> {
        await this.assertCollectionTaskWriteAccess(taskUuid, request);
        return this.rdsService.recordCollectionUploadProgress(
            taskUuid,
            dto,
            request.user.user,
        );
    }

    @Post('collection-tasks/:taskUuid/pause-upload')
    @LoggedIn()
    @OutputDto(null)
    async pauseCollectionUpload(
        @Param('taskUuid') taskUuid: string,
        @Req() request: AuthenticatedRequest,
    ): Promise<void> {
        await this.assertCollectionTaskWriteAccess(taskUuid, request);
        await this.rdsService.setCollectionUploadStatus(
            taskUuid,
            'paused',
            request.user.user,
        );
    }

    @Post('collection-tasks/:taskUuid/resume-upload')
    @LoggedIn()
    @ApiOkResponse({
        description: '恢复上传并返回可续传会话',
        type: CollectionUploadSessionResponseDto,
    })
    async resumeCollectionUpload(
        @Param('taskUuid') taskUuid: string,
        @Req() request: AuthenticatedRequest,
    ): Promise<CollectionUploadSessionResponseDto> {
        await this.assertCollectionTaskWriteAccess(taskUuid, request);
        return this.rdsService.createCollectionUploadSession(
            taskUuid,
            request.user.user,
        );
    }

    @Post('collection-tasks/:taskUuid/cancel-upload')
    @LoggedIn()
    @OutputDto(null)
    async cancelCollectionUpload(
        @Param('taskUuid') taskUuid: string,
        @Req() request: AuthenticatedRequest,
    ): Promise<void> {
        await this.assertCollectionTaskWriteAccess(taskUuid, request);
        await this.rdsService.setCollectionUploadStatus(
            taskUuid,
            'cancelled',
            request.user.user,
        );
    }

    @Post('collection-tasks/:taskUuid/finalize')
    @LoggedIn()
    @ApiOkResponse({
        description: '核对清单并将 Draft Dataset 转为 ready',
        type: CollectionTaskInitializationResponseDto,
    })
    async finalizeCollectionTask(
        @Param('taskUuid') taskUuid: string,
        @Body() dto: FinalizeCollectionTaskDto,
        @Req() request: AuthenticatedRequest,
    ): Promise<CollectionTaskInitializationResponseDto> {
        await this.assertCollectionTaskWriteAccess(taskUuid, request);
        if (dto.taskUuid !== taskUuid) {
            throw new ForbiddenException(
                'Task identifier does not match the route',
            );
        }
        return this.rdsService.finalizeCollectionTask(dto);
    }

    @Get('collection-tasks/:taskUuid')
    @LoggedIn()
    @ApiOkResponse({
        description: '读取采集任务及其 Dataset 上下文',
        type: CollectionTaskContextResponseDto,
    })
    async getCollectionTaskContext(
        @Param('taskUuid') taskUuid: string,
        @Req() request: AuthenticatedRequest,
    ): Promise<CollectionTaskContextResponseDto> {
        const projectUuid =
            await this.rdsService.getCollectionTaskProjectUuid(taskUuid);
        if (
            !(await this.projectGuardService.canAccessProject(
                request.user.user,
                projectUuid,
            ))
        ) {
            throw new ForbiddenException(
                'User cannot read this collection task',
            );
        }
        return this.rdsService.getCollectionTaskContext(taskUuid);
    }

    @Post('collection-tasks/:taskUuid/archive-mission')
    @LoggedIn()
    @ApiOkResponse({
        description: '返回采集任务关联的归档 Mission',
        type: CollectionTaskArchiveMissionResponseDto,
    })
    async ensureCollectionArchiveMission(
        @Param('taskUuid') taskUuid: string,
        @Body() dto: EnsureCollectionArchiveMissionDto,
        @Req() request: AuthenticatedRequest,
    ): Promise<CollectionTaskArchiveMissionResponseDto> {
        await this.assertCollectionTaskWriteAccess(taskUuid, request);
        return this.rdsService.ensureCollectionArchiveMission(
            taskUuid,
            request.user.user,
            dto.missionUuid,
        );
    }

    private async assertCollectionTaskWriteAccess(
        taskUuid: string,
        request: AuthenticatedRequest,
    ): Promise<void> {
        const projectUuid =
            await this.rdsService.getCollectionTaskProjectUuid(taskUuid);
        if (
            !(await this.projectGuardService.canAccessProject(
                request.user.user,
                projectUuid,
                AccessGroupRights.WRITE,
            ))
        ) {
            throw new ForbiddenException(
                'User cannot manage this collection task',
            );
        }
    }

    @Post('datasets')
    @ApiOkResponse({
        description: '创建数据集记录',
        type: RdsDatasetDto,
    })
    async createDataset(
        @Body() dto: CreateRdsDatasetDto,
    ): Promise<RdsDatasetDto> {
        return this.rdsService.createDataset(dto);
    }

    @Get('projects/:projectUuid/datasets')
    @LoggedIn()
    @ApiOkResponse({
        description: '获取项目下所有数据集摘要',
        type: [RdsDatasetSummaryDto],
    })
    async getDatasetsByProject(
        @Param('projectUuid') projectUuid: string,
        @Req() request: AuthenticatedRequest,
        @Query('source') source?: string,
        @Query('origin') origin?: string,
        @Query('scene') scene?: string,
        @Query('task') task?: string,
        @Query('grade') grade?: string,
        @Query('fidelityStatus') fidelityStatus?: string,
    ): Promise<RdsDatasetSummaryDto[]> {
        const user = request.user.user;
        const canRead = await this.projectGuardService.canAccessProject(
            user,
            projectUuid,
        );
        if (!canRead) {
            throw new ForbiddenException('User cannot read this project');
        }
        return this.rdsService.getDatasetsByProject(projectUuid, {
            source: source ?? origin,
            scene,
            task,
            grade,
            fidelityStatus,
            actorUuid: user.uuid,
        });
    }

    @Get('projects/:projectUuid/collection-tasks')
    @LoggedIn()
    @ApiOkResponse({
        description: '获取项目下的采集任务',
        type: [CollectionTaskSummaryDto],
    })
    async getCollectionTasksByProject(
        @Param('projectUuid') projectUuid: string,
        @Req() request: AuthenticatedRequest,
    ) {
        const canRead = await this.projectGuardService.canAccessProject(
            request.user.user,
            projectUuid,
        );
        if (!canRead) {
            throw new ForbiddenException('User cannot read this project');
        }
        return this.rdsService.getCollectionTasksByProject(projectUuid);
    }

    @Get('projects/:projectUuid/archive-bundles')
    @LoggedIn()
    @OutputDto(null)
    async listArchiveBundles(
        @Param('projectUuid') projectUuid: string,
        @Req() request: AuthenticatedRequest,
    ): Promise<RdsArchiveBundleSummary[]> {
        const user = request.user.user;
        if (
            !(await this.projectGuardService.canAccessProject(
                user,
                projectUuid,
            ))
        ) {
            throw new ForbiddenException('User cannot read this project');
        }
        return this.rdsService.listArchiveBundles(
            projectUuid,
            request.headers.cookie ?? '',
        );
    }

    @Get('projects/:projectUuid/costs')
    @LoggedIn()
    @OutputDto(null)
    async getProjectCosts(
        @Param('projectUuid') projectUuid: string,
        @Req() request: AuthenticatedRequest,
    ): Promise<RdsProjectCostReport> {
        const user = request.user.user;
        if (
            !(await this.projectGuardService.canAccessProject(
                user,
                projectUuid,
            ))
        ) {
            throw new ForbiddenException('User cannot read this project');
        }
        return this.rdsService.getProjectCosts(
            projectUuid,
            request.headers.cookie ?? '',
        );
    }

    @Get('archive-bundles/:bundleId/download')
    @LoggedIn()
    @OutputDto(null)
    async downloadArchiveBundle(
        @Param('bundleId') bundleId: string,
        @Req() request: AuthenticatedRequest,
    ): Promise<StreamableFile> {
        const match = /^([0-9a-f-]+)~(\d+)$/.exec(bundleId);
        if (!match) {
            throw new ForbiddenException('Invalid archive bundle identifier');
        }
        const projectUuid = await this.rdsService.getDatasetProjectUuid(
            match[1],
        );
        const user = request.user.user;
        if (
            !(await this.projectGuardService.canAccessProject(
                user,
                projectUuid,
            ))
        ) {
            const reason = 'User cannot read this project';
            await this.rdsService.recordArchiveAccessRefusal(
                projectUuid,
                user.uuid,
                bundleId,
                reason,
            );
            throw new ForbiddenException(reason);
        }
        const result = await this.rdsService.downloadArchiveBundle(
            bundleId,
            request.headers.cookie ?? '',
            user.uuid,
        );
        return new StreamableFile(result.content, {
            type: 'application/zip',
            disposition: `attachment; filename="${result.filename}"`,
        });
    }

    @Post('projects/:projectUuid/authorization-grade')
    @AdminOnly()
    @OutputDto(null)
    async setProjectAuthorizationGrade(
        @Param('projectUuid') projectUuid: string,
        @Body() dto: SetRdsAuthorizationGradeDto,
    ): Promise<void> {
        await this.rdsService.setProjectAuthorizationGrade(
            projectUuid,
            dto.grade,
        );
    }

    @Get('datasets/:uuid')
    @LoggedIn()
    @ApiOkResponse({
        description: '获取数据集详情',
        type: RdsDatasetDto,
    })
    async getDataset(
        @Param('uuid') uuid: string,
        @Query('grade') grade: string | undefined,
        @Req() request: AuthenticatedRequest,
    ): Promise<RdsDatasetDto> {
        const projectUuid = await this.rdsService.getDatasetProjectUuid(uuid);
        const canRead = await this.projectGuardService.canAccessProject(
            request.user.user,
            projectUuid,
        );
        if (!canRead) {
            throw new ForbiddenException(
                'User cannot read this dataset project',
            );
        }
        return this.rdsService.getDataset(uuid, grade, request.user.user.uuid);
    }

    @Get('datasets/:uuid/provenance')
    @LoggedIn()
    @OutputDto(null)
    async getDatasetProvenance(
        @Param('uuid') uuid: string,
        @Query('source') source: string | undefined,
        @Query('fidelityStatus') fidelityStatus: string | undefined,
        @Query('grade') grade: string | undefined,
        @Req() request: AuthenticatedRequest,
    ): Promise<Omit<RdsDatasetProvenanceResult, 'projectUuid'>> {
        const projectUuid = await this.rdsService.getDatasetProjectUuid(uuid);
        const canRead = await this.projectGuardService.canAccessProject(
            request.user.user,
            projectUuid,
        );
        if (!canRead) {
            throw new ForbiddenException(
                'User cannot read this dataset project',
            );
        }
        const result = await this.rdsService.getDatasetProvenance(uuid, {
            source,
            fidelityStatus,
            grade,
            actorUuid: request.user.user.uuid,
        });
        return {
            datasetUuid: result.datasetUuid,
            authorizationGrade: result.authorizationGrade,
            excludedEpisodeCount: result.excludedEpisodeCount,
            episodes: result.episodes,
        };
    }

    @Delete('datasets/:uuid')
    @OutputDto(null)
    async deleteDataset(@Param('uuid') uuid: string): Promise<void> {
        return this.rdsService.deleteDataset(uuid);
    }

    @Post('datasets/:uuid/results')
    @ApiOkResponse({
        description: '保存完整的结构化处理结果',
        type: RdsDatasetDto,
    })
    async saveResults(
        @Param('uuid') uuid: string,
        @Body() dto: SaveRdsResultsDto,
    ): Promise<RdsDatasetDto> {
        return this.rdsService.saveResults(uuid, dto);
    }

    @Get('datasets/:uuid/cleaning-summary')
    @LoggedIn()
    @ApiOkResponse({
        description: '获取清洗摘要',
        type: RdsCleaningSummaryDto,
    })
    async getCleaningSummary(
        @Param('uuid') uuid: string,
        @Query('grade') grade: string | undefined,
        @Req() request: AuthenticatedRequest,
    ): Promise<RdsCleaningSummaryDto> {
        const projectUuid = await this.rdsService.getDatasetProjectUuid(uuid);
        const canRead = await this.projectGuardService.canAccessProject(
            request.user.user,
            projectUuid,
        );
        if (!canRead) {
            throw new ForbiddenException(
                'User cannot read this dataset project',
            );
        }
        return this.rdsService.getCleaningSummary(
            uuid,
            grade,
            request.user.user.uuid,
        );
    }

    @Post('datasets/:uuid/filter-results')
    @ApiOkResponse({
        description: '保存过滤结果',
        type: [RdsFilterResultDto],
    })
    async saveFilterResults(
        @Param('uuid') uuid: string,
        @Body() results: CreateRdsFilterResultDto[],
    ): Promise<RdsFilterResultDto[]> {
        return this.rdsService.saveFilterResults(uuid, results);
    }

    @Get('datasets/:uuid/filter-results')
    @LoggedIn()
    @ApiOkResponse({
        description: '获取过滤结果',
        type: [RdsFilterResultDto],
    })
    async getFilterResults(
        @Param('uuid') uuid: string,
        @Query('grade') grade: string | undefined,
        @Req() request: AuthenticatedRequest,
    ): Promise<RdsFilterResultDto[]> {
        const projectUuid = await this.rdsService.getDatasetProjectUuid(uuid);
        const canRead = await this.projectGuardService.canAccessProject(
            request.user.user,
            projectUuid,
        );
        if (!canRead) {
            throw new ForbiddenException(
                'User cannot read this dataset project',
            );
        }
        return this.rdsService.getFilterResults(
            uuid,
            grade,
            request.user.user.uuid,
        );
    }
}

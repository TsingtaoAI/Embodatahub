/**
 * 「使用记录」的读接口, 外加前端 beacon 的落点。
 *
 * 写操作由全局的 `UsageLogInterceptor` 自己记(见 routing/interceptors), 这里只管两件:
 * 收前端路由 beacon, 以及把表里的数据给管理页读出来。
 */

import { ApiOkResponse } from '@/decorators';
import { UsageLogService } from '@/services/usage/usage-log.service';
import { moduleIds, resolveModule } from '@/services/usage/usage-modules';
import {
    UsageEventsDto,
    UsageModulesDto,
    UsagePageViewDto,
    UsagePageViewResponseDto,
    UsageQueryDto,
    UsageStatsDto,
    UsageStatsQueryDto,
} from '@rslstudio/api-dto';
import { Body, Controller, Get, Post, Query } from '@nestjs/common';
import { ApiOperation } from '@nestjs/swagger';
import { AddUser, AuthHeader } from '../auth/parameter-decorator';
import { AdminOnly, LoggedIn } from '../auth/roles.decorator';

@Controller('usage')
export class UsageController {
    constructor(private readonly usageLog: UsageLogService) {}

    @Post('page-view')
    @LoggedIn()
    @ApiOperation({ summary: '记一次页面浏览(前端路由 beacon)' })
    @ApiOkResponse({ type: UsagePageViewResponseDto })
    pageView(
        @Body() body: UsagePageViewDto,
        @AddUser() auth: AuthHeader,
    ): UsagePageViewResponseDto {
        const { user } = auth;
        this.usageLog.record({
            userUuid: user.uuid,
            userName: user.name,
            userRole: user.role === undefined ? null : String(user.role),
            source: 'page',
            path: body.path,
        });

        // 回解析结果: 模块名是服务端判的, 前端能据此自查映射对不对。
        return { module: resolveModule(body.path) };
    }

    @Get('events')
    @AdminOnly()
    @ApiOperation({ summary: '使用记录列表(管理员)' })
    @ApiOkResponse({ type: UsageEventsDto })
    async events(@Query() query: UsageQueryDto): Promise<UsageEventsDto> {
        return this.usageLog.findEvents(query);
    }

    @Get('stats')
    @AdminOnly()
    @ApiOperation({ summary: '最近 N 天的使用概览(管理员)' })
    @ApiOkResponse({ type: UsageStatsDto })
    async stats(@Query() query: UsageStatsQueryDto): Promise<UsageStatsDto> {
        return this.usageLog.stats(query.days);
    }

    @Get('modules')
    @LoggedIn()
    @ApiOperation({ summary: '已知的功能模块 id 列表(前端筛选下拉用)' })
    @ApiOkResponse({ type: UsageModulesDto })
    modules(): UsageModulesDto {
        return { ids: moduleIds() };
    }
}

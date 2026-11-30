/**
 * 管理员设置页的后端。整组路由都挂 `@AdminOnly()`。
 *
 * 注意前端菜单里隐藏入口**不是**安全边界 —— 真正的闸是这里的 guard(它还会拒掉 CLI key,
 * 见 AdminOnlyGuard)。前端隐藏只是别让普通用户看见一个点了必然 403 的菜单。
 */

import { ApiOkResponse, OutputDto } from '@/decorators';
import {
    InvalidSettingError,
    SettingsService,
    UnknownSettingError,
} from '@/services/settings/settings.service';
import { emailAvailable, smsAvailable } from '@/services/verification/config';
import {
    Channel,
    VerificationService,
    normalizeTarget,
} from '@/services/verification/verification.service';
import {
    SettingsGroupDto,
    SettingsGroupsDto,
    TestChannelDto,
    TestChannelResponseDto,
    UpdateSettingsDto,
} from '@rslstudio/api-dto';
import {
    BadRequestException,
    Body,
    Controller,
    Get,
    NotFoundException,
    Param,
    Post,
    Put,
} from '@nestjs/common';
import { ApiOperation } from '@nestjs/swagger';
import { AddUser, AuthHeader } from '../auth/parameter-decorator';
import { AdminOnly } from '../auth/roles.decorator';

@Controller('settings')
export class SettingsController {
    constructor(
        private readonly settings: SettingsService,
        private readonly verification: VerificationService,
    ) {}

    @Get('groups')
    @AdminOnly()
    @ApiOperation({ summary: '设置分组列表' })
    @ApiOkResponse({ type: SettingsGroupsDto })
    @OutputDto(SettingsGroupsDto)
    groups(): SettingsGroupsDto {
        return { ids: this.settings.groupIds() as SettingsGroupsDto['ids'] };
    }

    @Get('groups/:group')
    @AdminOnly()
    @ApiOperation({ summary: '某个设置分组的当前值(密钥只回掩码)' })
    @ApiOkResponse({ type: SettingsGroupDto })
    @OutputDto(SettingsGroupDto)
    getGroup(@Param('group') group: string): SettingsGroupDto {
        return this.view(group);
    }

    @Put('groups/:group')
    @AdminOnly()
    @ApiOperation({ summary: '改某个设置分组' })
    @ApiOkResponse({ type: SettingsGroupDto })
    @OutputDto(SettingsGroupDto)
    async updateGroup(
        @Param('group') group: string,
        @Body() body: UpdateSettingsDto,
        @AddUser() auth: AuthHeader,
    ): Promise<SettingsGroupDto> {
        try {
            const view = await this.settings.update(
                group,
                body.values,
                auth.user.uuid,
            );
            if (!view) throw new NotFoundException(`未知的设置分组: ${group}`);
            return this.decorate(group, view);
        } catch (error) {
            if (
                error instanceof UnknownSettingError ||
                error instanceof InvalidSettingError
            ) {
                throw new BadRequestException(error.message);
            }
            throw error;
        }
    }

    @Post('verification/test')
    @AdminOnly()
    @ApiOperation({
        summary: '给填的凭证发一条测试短信/邮件(不签发验证码)',
    })
    @ApiOkResponse({ type: TestChannelResponseDto })
    @OutputDto(TestChannelResponseDto)
    async testChannel(
        @Body() body: TestChannelDto,
        @AddUser() auth: AuthHeader,
    ): Promise<TestChannelResponseDto> {
        const target = normalizeTarget(body.channel, body.target);
        if (target === null) {
            throw new BadRequestException(
                body.channel === 'sms'
                    ? '手机号格式不正确'
                    : '邮箱格式不正确',
            );
        }
        return this.verification.testSend(
            body.channel as Channel,
            target,
            auth.user.uuid,
        );
    }

    private view(group: string): SettingsGroupDto {
        const fields = this.settings.groupView(group);
        if (!fields) throw new NotFoundException(`未知的设置分组: ${group}`);
        return this.decorate(group, fields);
    }

    /** 只有 verification 组有派生出来的「通道现在可用吗」。 */
    private decorate(
        group: string,
        fields: SettingsGroupDto['fields'],
    ): SettingsGroupDto {
        return {
            id: group as SettingsGroupDto['id'],
            fields,
            secretWritable: this.settings.secretWritable(),
            ...(group === 'verification'
                ? { smsAvailable: smsAvailable(), emailAvailable: emailAvailable() }
                : {}),
        };
    }
}

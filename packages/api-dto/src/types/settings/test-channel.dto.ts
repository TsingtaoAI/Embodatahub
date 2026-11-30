/**
 * 「测试发送」的契约: 填完凭证点一下, 不真注册就能验通签名/模板/发信地址。
 *
 * 走的是和真实发送同一段代码(aliyun-sms.client / smtp.client), 但**不经过签发流程** ——
 * 所以不会在 Redis 里留下一个「管理员没看见、但确实有效」的验证码。
 */

import { ApiProperty } from '@nestjs/swagger';
import { IsBoolean, IsIn, IsString, MaxLength, MinLength } from 'class-validator';

import {
    VERIFICATION_CHANNELS,
    VerificationChannel,
} from '../verification.dto';

export class TestChannelDto {
    @ApiProperty({ enum: VERIFICATION_CHANNELS, example: 'sms' })
    @IsIn(VERIFICATION_CHANNELS)
    channel!: VerificationChannel;

    @ApiProperty({
        description: '手机号或邮箱, 后端会归一化',
        example: '13812345678',
    })
    @IsString()
    @MinLength(1)
    @MaxLength(320)
    target!: string;
}

export class TestChannelResponseDto {
    @ApiProperty({ description: '通道是否接受了这条消息' })
    @IsBoolean()
    ok!: boolean;

    /** 失败时给管理员看的原始原因(签名不合法 / 认证失败 / 连接超时…)。 */
    @ApiProperty({ example: '' })
    @IsString()
    detail!: string;
}

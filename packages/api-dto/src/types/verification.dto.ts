/**
 * 验证码注册 / 登录的请求与响应契约。
 *
 * 这几个 DTO 放在共享包里而不是后端本地: 前后端的 tsconfig/webpack 都把 @rslstudio/api-dto
 * 指到 `src`, 所以放这儿是零成本的, 前端能直接复用同一份类型。
 */

import { ApiProperty } from '@nestjs/swagger';
import {
    IsEmail,
    IsIn,
    IsOptional,
    IsString,
    Matches,
    MaxLength,
    MinLength,
} from 'class-validator';

export const VERIFICATION_CHANNELS = ['sms', 'email'] as const;
export const VERIFICATION_PURPOSES = ['register', 'login'] as const;

export type VerificationChannel = (typeof VERIFICATION_CHANNELS)[number];
export type VerificationPurpose = (typeof VERIFICATION_PURPOSES)[number];

/** 验证码一律 6 位数字(签发侧用 crypto.randomInt(100000, 1000000))。 */
const CODE_PATTERN = /^\d{6}$/;

export class SendCodeDto {
    @ApiProperty({ enum: VERIFICATION_CHANNELS, example: 'sms' })
    @IsIn(VERIFICATION_CHANNELS)
    channel!: VerificationChannel;

    @ApiProperty({
        description: '手机号(中国大陆)或邮箱',
        example: '13812345678',
    })
    @IsString()
    @MinLength(1)
    @MaxLength(320)
    target!: string;

    @ApiProperty({ enum: VERIFICATION_PURPOSES, example: 'register' })
    @IsIn(VERIFICATION_PURPOSES)
    purpose!: VerificationPurpose;
}

export class SendCodeResponseDto {
    @ApiProperty({ example: true })
    sent!: boolean;

    @ApiProperty({ description: '多少秒后才能再要一次', example: 60 })
    cooldownSeconds!: number;
}

export class RegisterWithCodeDto {
    @ApiProperty({ example: '张三' })
    @IsString()
    @MinLength(1)
    @MaxLength(100)
    name!: string;

    @ApiProperty({ enum: VERIFICATION_CHANNELS, example: 'sms' })
    @IsIn(VERIFICATION_CHANNELS)
    channel!: VerificationChannel;

    @ApiProperty({ example: '13812345678' })
    @IsString()
    @MinLength(1)
    @MaxLength(320)
    target!: string;

    @ApiProperty({ example: '123456' })
    @Matches(CODE_PATTERN, { message: '验证码为 6 位数字' })
    code!: string;

    /**
     * 选填。手机号注册可以不设密码 —— 之后凭验证码也能登录。
     * 注意: 空串不算「没填」(IsOptional 只放过 null/undefined), 前端应当整个字段不发。
     */
    @ApiProperty({ required: false, example: 'my-secret-password' })
    @IsOptional()
    @IsString()
    @MinLength(8)
    @MaxLength(128)
    password?: string;

    /**
     * 选填。手机号注册时顺手填的邮箱, 只作联系/记录用 —— 它没被验证过,
     * `emailVerifiedAt` 仍为空。
     */
    @ApiProperty({ required: false, example: 'user@example.com' })
    @IsOptional()
    @IsEmail()
    email?: string;
}

export class LoginWithCodeDto {
    @ApiProperty({ enum: VERIFICATION_CHANNELS, example: 'sms' })
    @IsIn(VERIFICATION_CHANNELS)
    channel!: VerificationChannel;

    @ApiProperty({ example: '13812345678' })
    @IsString()
    @MinLength(1)
    @MaxLength(320)
    target!: string;

    @ApiProperty({ example: '123456' })
    @Matches(CODE_PATTERN, { message: '验证码为 6 位数字' })
    code!: string;
}

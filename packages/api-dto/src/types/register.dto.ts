import { ApiProperty } from '@nestjs/swagger';
import {
    IsEmail,
    IsOptional,
    IsString,
    MaxLength,
    MinLength,
} from 'class-validator';

export class RegisterDto {
    @ApiProperty({ example: 'John Doe' })
    @IsString()
    @MinLength(1)
    @MaxLength(100)
    name!: string;

    @ApiProperty({ example: 'user@example.com' })
    @IsEmail()
    email!: string;

    @ApiProperty({ example: 'my-secret-password' })
    @IsString()
    @MinLength(8)
    @MaxLength(128)
    password!: string;

    /**
     * 选填。不收验证码, 只作联系/记录用。后端会归一化成 E.164(+86…) 再落库。
     *
     * 空串不算「没填」(IsOptional 只放过 null/undefined), 前端留空时应当整个字段不发。
     */
    @ApiProperty({ required: false, example: '13812345678' })
    @IsOptional()
    @IsString()
    @MaxLength(32)
    phone?: string;
}

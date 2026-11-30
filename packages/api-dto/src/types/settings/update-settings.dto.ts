import { ApiProperty } from '@nestjs/swagger';
import { IsObject } from 'class-validator';

export class UpdateSettingsDto {
    /**
     * 只提交**真正改过**的字段。三种语义刻意分开:
     * - key 缺席 = 不动
     * - 空串     = 清除覆盖, 回落到 `.env` / 默认值
     * - 有值     = 写入
     *
     * 值一律按字符串传(布尔传 'true'/'false'), 由后端按注册表的类型解释 ——
     * 这样前端不必猜每个字段该是 number 还是 boolean。
     */
    @ApiProperty({
        type: 'object',
        additionalProperties: { type: 'string' },
        example: { 'verification.sms.enabled': 'true' },
    })
    @IsObject()
    values!: Record<string, string>;
}

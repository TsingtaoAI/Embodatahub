import { SettingsService } from '@/services/settings/settings.service';
import { VerificationService } from '@/services/verification/verification.service';
import { Module } from '@nestjs/common';
import { TypeOrmModule } from '@nestjs/typeorm';
import { SettingEntity } from '@rslstudio/backend-common/entities/settings/setting.entity';
import { SettingsController } from './settings.controller';

/**
 * 设置模块。
 *
 * 被 AppModule 引入这件事本身就是必需的 —— `SettingsService.onModuleInit()` 负责把库里的值
 * 水合进同步缓存, 而 `verification/config.ts` 是同步读那个缓存的。漏了这个 import,
 * 界面能存但配置不生效。
 *
 * `@AdminOnly()` 用的 AdminOnlyGuard 由 @Global 的 AuthModule 提供, 这里不必重复声明。
 */
@Module({
    imports: [TypeOrmModule.forFeature([SettingEntity])],
    controllers: [SettingsController],
    providers: [SettingsService, VerificationService],
})
export class SettingsModule {}

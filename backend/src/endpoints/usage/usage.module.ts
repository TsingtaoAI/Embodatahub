import { UsageLogInterceptor } from '@/routing/interceptors/usage-log.interceptor';
import { UsageLogService } from '@/services/usage/usage-log.service';
import { Module } from '@nestjs/common';
import { APP_INTERCEPTOR } from '@nestjs/core';
import { TypeOrmModule } from '@nestjs/typeorm';
import { UsageEventEntity } from '@rslstudio/backend-common/entities/usage/usage-event.entity';
import { UsageController } from './usage.controller';

/**
 * 使用记录模块。
 *
 * 写操作钩子(UsageLogInterceptor)注册成 APP_INTERCEPTOR 而不是全局中间件: 浏览器用户的
 * `request.user` 是 JWT guard 在路由阶段才填的, 中间件跑在 guard 之前拿不到。
 *
 * `@AdminOnly()` 的 AdminOnlyGuard 由 @Global 的 AuthModule 提供, 这里不必声明。
 */
@Module({
    imports: [TypeOrmModule.forFeature([UsageEventEntity])],
    controllers: [UsageController],
    providers: [
        UsageLogService,
        { provide: APP_INTERCEPTOR, useClass: UsageLogInterceptor },
    ],
    exports: [UsageLogService],
})
export class UsageModule {}

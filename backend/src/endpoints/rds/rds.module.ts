import { Module } from '@nestjs/common';
import { TypeOrmModule } from '@nestjs/typeorm';
import {
    ProjectEntity,
    RdsAccessAuditEntity,
    RdsCleaningResultEntity,
    RdsDatasetEntity,
    RdsEpisodeEntity,
    RdsFilterResultEntity,
} from '@rslstudio/backend-common';
import { AuthModule } from '../auth/auth.module';
import { RdsController } from './rds.controller';
import { RdsService } from './rds.service';

@Module({
    imports: [
        AuthModule,
        TypeOrmModule.forFeature([
            RdsDatasetEntity,
            RdsEpisodeEntity,
            RdsCleaningResultEntity,
            RdsFilterResultEntity,
            ProjectEntity,
            RdsAccessAuditEntity,
        ]),
    ],
    providers: [RdsService],
    exports: [RdsService],
    controllers: [RdsController],
})
export class RdsModule {}

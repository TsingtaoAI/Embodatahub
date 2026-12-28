import { Module } from '@nestjs/common';
import { TypeOrmModule } from '@nestjs/typeorm';
import {
    CollectionTaskEntity,
    MissionEntity,
    ProjectEntity,
    RdsAccessAuditEntity,
    RdsCleaningResultEntity,
    RdsDatasetEntity,
    RdsEpisodeEntity,
    RdsFilterResultEntity,
} from '@rslstudio/backend-common';
import { StorageModule } from '@rslstudio/backend-common/modules/storage/storage.module';
import { AuthModule } from '../auth/auth.module';
import { ProjectModule } from '../project/project.module';
import { RdsController } from './rds.controller';
import { RdsService } from './rds.service';

@Module({
    imports: [
        AuthModule,
        ProjectModule,
        StorageModule,
        TypeOrmModule.forFeature([
            RdsDatasetEntity,
            RdsEpisodeEntity,
            RdsCleaningResultEntity,
            RdsFilterResultEntity,
            ProjectEntity,
            CollectionTaskEntity,
            MissionEntity,
            RdsAccessAuditEntity,
        ]),
    ],
    providers: [RdsService],
    exports: [RdsService],
    controllers: [RdsController],
})
export class RdsModule {}

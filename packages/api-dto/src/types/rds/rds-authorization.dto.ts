import { ApiProperty } from '@nestjs/swagger';
import { IsIn } from 'class-validator';

export const RDS_AUTHORIZATION_GRADES = [
    'real_only',
    'synthetic_only',
] as const;

export type RdsAuthorizationGrade = (typeof RDS_AUTHORIZATION_GRADES)[number];

export class SetRdsAuthorizationGradeDto {
    @ApiProperty({ enum: RDS_AUTHORIZATION_GRADES })
    @IsIn(RDS_AUTHORIZATION_GRADES)
    grade!: RdsAuthorizationGrade;
}

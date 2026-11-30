import type { FileWithTopicDto } from '@rslstudio/api-dto/types/file/file.dto';
import type { FlatMissionDto } from '@rslstudio/api-dto/types/mission/mission.dto';
import { formatDate } from 'src/services/date-formating';
import { formatSize } from 'src/services/general-formatting';

import type { ProjectWithAccessRightsDto } from '@rslstudio/api-dto/types/project/project-access.dto';
import type { ProjectWithMissionCountDto } from '@rslstudio/api-dto/types/project/project-with-mission-count.dto';
import { i18n } from 'src/boot/i18n';

export interface ProjectColumnType {
    name: string;
    required?: boolean;
    label: string;
    align: string;
    field?: // eslint-disable-next-line @typescript-eslint/no-explicit-any
        | ((row: ProjectWithMissionCountDto) => any)
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        | ((row: ProjectWithAccessRightsDto) => any)
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        | ((row: FlatMissionDto) => any)
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        | ((row: FileWithTopicDto) => any);
    format?: ((value: string) => string) | ((value: number) => string);
    sortable?: boolean;
    style?: string;
    sort?: (
        _a: string,
        _b: string,
        a: FileWithTopicDto,
        b: FileWithTopicDto,
    ) => number;
}

export const explorerPageTableColumns: ProjectColumnType[] = [
    {
        name: 'name',
        required: true,
        get label() { return i18n.global.t('explorerColumn.projectName'); },
        align: 'left',
        field: (row: ProjectWithMissionCountDto) => row.name,
        format: (value: string) => value,
        sortable: true,
        style: 'width: 140px',
    },
    {
        name: 'description',
        required: true,
        get label() { return i18n.global.t('common.description'); },
        align: 'left',
        field: (row: ProjectWithMissionCountDto) => row.description,
        format: (value: string) => value,
        sortable: true,
    },

    {
        name: 'creator',
        required: true,
        get label() { return i18n.global.t('common.creator'); },
        align: 'left',
        field: (row: ProjectWithMissionCountDto) => row.creator.name,
        format: (value: number) => value.toString(),
        style: 'min-width: 100px',
        sortable: true,
    },
    {
        name: 'createdAt',
        required: true,
        get label() { return i18n.global.t('action.createdDate'); },
        align: 'left',
        field: (row: ProjectWithMissionCountDto) => row.createdAt,
        format: (value: string) => formatDate(new Date(value)),
        sortable: true,
    },
    {
        name: 'nrOfMissions',
        required: true,
        get label() { return i18n.global.t('explorerColumn.missionCount'); },
        align: 'right',
        style: 'min-width: 100px',
        field: (row: ProjectWithMissionCountDto) => row.missionCount,
        format: (value: number) => value.toString(),
    },
    {
        name: 'size',
        required: true,
        get label() { return i18n.global.t('common.size'); },
        align: 'left',
        field: (row: ProjectWithMissionCountDto) => row.size,
        format: formatSize,
    },
    {
        name: 'project-action',
        label: '',
        style: 'width: 10px',
        align: 'center',
    },
];

export const projectAccessColumns: ProjectColumnType[] = [
    {
        name: 'name',
        required: true,
        get label() { return i18n.global.t('explorerColumn.projectName'); },
        align: 'left',
        field: (row: ProjectWithAccessRightsDto) => row.name,
        format: (value: string) => value,
        sortable: true,
        style: 'width: 140px',
    },
    {
        name: 'description',
        required: true,
        get label() { return i18n.global.t('common.description'); },
        align: 'left',
        field: (row: ProjectWithAccessRightsDto) => row.description,
        format: (value: string) => value,
        sortable: true,
    },
    {
        name: 'createdAt',
        required: true,
        get label() { return i18n.global.t('action.createdAt'); },
        align: 'left',
        field: (row: ProjectWithAccessRightsDto) => row.createdAt,
        format: (value: string) => formatDate(new Date(value)),
        sortable: true,
    },
    {
        name: 'project-action',
        label: '',
        style: 'width: 10px',
        align: 'center',
    },
];

export const missionColumns: ProjectColumnType[] = [
    {
        name: 'name',
        required: true,
        get label() { return i18n.global.t('common.mission'); },
        align: 'left',
        field: (row: FlatMissionDto) => row.name,
        format: (value: string) => value,
    },
    {
        name: 'NrOfFiles',
        required: true,
        get label() { return i18n.global.t('explorerColumn.fileCount'); },
        align: 'left',
        field: (row: FlatMissionDto) => row.filesCount,
        format: (value: number) => value.toString(),
    },
    {
        name: 'creator',
        required: true,
        get label() { return i18n.global.t('common.creator'); },
        align: 'left',
        field: (row: FlatMissionDto) => row.creator.name,
        format: (value: number) => value.toString(),
        style: 'min-width: 100px',
        sortable: false,
    },
    {
        name: 'Created',
        required: true,
        get label() { return i18n.global.t('action.createdDate'); },
        align: 'left',
        field: (row: FlatMissionDto) => row.createdAt,
        format: (value: string) => formatDate(new Date(value)),
    },
    {
        name: 'tagverification',
        required: true,
        get label() { return i18n.global.t('explorerColumn.tagVerification'); },
        align: 'left',
        style: 'min-width: 180px',
    },

    {
        name: 'Size',
        required: true,
        get label() { return i18n.global.t('common.size'); },
        align: 'left',
        field: (row: FlatMissionDto) => row.size,
        format: formatSize,
    },

    {
        name: 'missionaction',
        label: '',
        style: 'width: 10px',
        align: 'center',
    },
];

export const fileColumns: ProjectColumnType[] = [
    {
        name: 'state',
        required: true,
        get label() { return i18n.global.t('common.status'); },
        style: 'width: 100px',
        align: 'center',
        sortable: true,
    },
    {
        name: 'filename',
        required: true,
        get label() { return i18n.global.t('file.files'); },
        align: 'left',
        field: (row: FileWithTopicDto) => row.filename,
        format: (value: string) => value,
        sortable: true,
    },
    {
        name: 'cats',
        required: false,
        get label() { return i18n.global.t('explorerColumn.category'); },
        align: 'right',
    },
    {
        name: 'createdAt',
        required: true,
        get label() { return i18n.global.t('action.createdDate'); },
        align: 'left',
        field: (row: FileWithTopicDto) => row.date,
        format: (value: string) => formatDate(new Date(value)),
        sortable: true,
    },
    {
        name: 'size',
        required: true,
        get label() { return i18n.global.t('common.size'); },
        align: 'left',
        field: (row: FileWithTopicDto) => row.size,
        format: formatSize,
        sort: (
            _a: string,
            _b: string,
            a: FileWithTopicDto,
            b: FileWithTopicDto,
        ) => a.size - b.size,
        style: 'width: 40px',
        sortable: true,
    },
    {
        name: 'fileaction',
        required: true,
        label: '',
        style: 'width: 10px',
        align: 'center',
    },
];

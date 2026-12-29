<template>
    <q-header class="bg-default text-grey-8 q-px-lg">
        <q-toolbar class="q-pa-none height-xxl">
            <q-toolbar-title
                shrink
                class="q-pa-none"
                @click="navigateBackToHome"
            >
                <RslStudioLogo class="q-pr-lg" />
            </q-toolbar-title>

            <q-separator vertical />

            <header-tabs
                :main-menu="mainMenu"
                class="q-ml-lg header-navigation"
            />

            <Suspense>
                <header-right-menu class="header-actions" />
            </Suspense>
        </q-toolbar>
        <bread-crumbs-navigation />
    </q-header>
</template>

<script setup lang="ts">
import { UserRole } from '@rslstudio/shared';
import RslStudioLogo from 'src/components/images/rslstudio-logo.vue';
import environment from 'src/environment';
import { useUser } from 'src/hooks/query-hooks';
import ROUTES from 'src/router/routes';
import { computed } from 'vue';
import { useI18n } from 'vue-i18n';
import { useRouter } from 'vue-router';
import BreadCrumbsNavigation from './bread-crumb-navigation.vue';
import HeaderRightMenu from './header-right-menu.vue';
import HeaderTabs, { MainMenu } from './header-tabs.vue';

const $router = useRouter();
const { t } = useI18n();
const { data: user } = useUser();

const mainMenu = computed<MainMenu[]>(() => {
    const menu: MainMenu[] = [
        {
            title: t('header.dashboard'),
            icon: 'sym_o_dashboard',
            to: ROUTES.DASHBOARD.path,
            subpageNames: [],
        },
        // 先有项目和采集任务, 才谈得上把数据挂到哪个 mission 上做质检 —— 顺序按使用流程排。
        {
            title: t('header.projectMgmt'),
            icon: 'sym_o_box',
            to: ROUTES.PROJECTS.path,
            subpageNames: [
                ROUTES.FILES.name,
                ROUTES.MISSIONS.name,
                ROUTES.FILE.name,
                ROUTES.PROJECT_DATASETS.name,
            ],
        },
        {
            title: t('header.dataCollection'),
            icon: 'sym_o_videocam',
            to: ROUTES.DATA_COLLECTION_TASKS.path,
            subpageNames: [
                ROUTES.DATA_COLLECTION_EGODATA_VIDEO.name,
                ROUTES.DATA_COLLECTION_TELEOP.name,
                ROUTES.DATA_COLLECTION_UMI.name,
                ROUTES.DATA_COLLECTION_MOCAP.name,
                ROUTES.DATA_COLLECTION_SIMULATION.name,
                ROUTES.DATA_COLLECTION_OPEN_DATASETS.name,
                ROUTES.DATA_COLLECTION_ALIGNMENT.name,
                ROUTES.COLLECTION_TASK_WIZARD.name,
                ROUTES.DATA_COLLECTION_TASKS.name,
            ],
            children: [
                {
                    title: t('mission.createMission'),
                    to: ROUTES.COLLECTION_TASK_WIZARD.path,
                },
                {
                    title: t('header.videoProcessing'),
                    to: ROUTES.DATA_COLLECTION_EGODATA_VIDEO.path,
                },
                {
                    title: t('header.teleop'),
                    to: ROUTES.DATA_COLLECTION_TELEOP.path,
                },
                {
                    title: t('header.umi'),
                    to: ROUTES.DATA_COLLECTION_UMI.path,
                },
                {
                    title: t('header.mocap'),
                    to: ROUTES.DATA_COLLECTION_MOCAP.path,
                },
                {
                    title: t('header.simulation'),
                    to: ROUTES.DATA_COLLECTION_SIMULATION.path,
                },
                {
                    title: t('header.openDatasets'),
                    to: ROUTES.DATA_COLLECTION_OPEN_DATASETS.path,
                },
                {
                    title: t('header.alignment'),
                    to: ROUTES.DATA_COLLECTION_ALIGNMENT.path,
                },
            ],
        },
        {
            title: t('header.datasetQuality'),
            icon: 'sym_o_checklist',
            to: ROUTES.ROBOT_DATA_STUDIO_VUE.path,
            subpageNames: [
                ROUTES.ROBOT_DATA_STUDIO.name,
                ROUTES.ROBOT_DATA_STUDIO_REACT.name,
                ROUTES.ROBOT_DATA_STUDIO_VUE.name,
                ROUTES.ROBOT_DATA_STUDIO_VLM.name,
                ROUTES.ROBOT_DATA_STUDIO_IMPORT.name,
            ],
            children: [
                ...(import.meta.env.DEV
                    ? [
                          {
                              title: t('header.datasetQualityReact'),
                              to: ROUTES.ROBOT_DATA_STUDIO_REACT.path,
                          },
                      ]
                    : []),
                {
                    title: t('header.datasetQualityVue'),
                    to: ROUTES.ROBOT_DATA_STUDIO_VUE.path,
                },
                {
                    title: t('header.vlmSettings'),
                    to: ROUTES.ROBOT_DATA_STUDIO_VLM.path,
                },
                {
                    title: t('header.importDataset'),
                    to: ROUTES.ROBOT_DATA_STUDIO_IMPORT.path,
                },
                {
                    title: t('header.streamMonitor'),
                    to: ROUTES.STREAM_MONITOR.path,
                },
            ],
        },
        {
            title: t('header.dataTable'),
            icon: 'sym_o_database',
            to: ROUTES.DATATABLE.path,
            subpageNames: [],
        },
        {
            title: t('header.taskQueue'),
            icon: 'sym_o_analytics',
            to: '/actions',
            subpageNames: [ROUTES.ANALYSIS_DETAILS.name, ROUTES.ACTION.name],
        },
        // 教学入口（20 人共享一张卡）挂在「3D场景可视化」下，二级菜单与「数据采集」同构：
        // 内嵌一份 + 独立窗口一份（全屏投屏/学员直接开）。
        {
            title: t('header.sceneVisualization'),
            icon: 'sym_o_3d_rotation',
            to: ROUTES.SPARK_STUDIO.path,
            subpageNames: [],
            children: [
                {
                    title: t('header.sceneVisualization'),
                    to: ROUTES.SPARK_STUDIO.path,
                },
                {
                    title: t('header.robotSimulation'),
                    to: ROUTES.CLASSROOM_STUDIO.path,
                },
                {
                    title: t('header.classroomWindow'),
                    to: environment.CLASSROOM_URL,
                    external: true,
                },
            ],
        },
        {
            title: t('header.modelTraining'),
            icon: 'sym_o_model_training',
            to: ROUTES.WORLD_MODEL.path,
            subpageNames: [],
        },
        {
            title: t('header.accessControl'),
            icon: 'sym_o_lock',
            to: ROUTES.ACCESS_GROUPS.path,
            subpageNames: [ROUTES.ACCESS_GROUP.name],
        },
    ];

    // 只有管理员多这一项。藏起来只是别让普通用户看见一个点了必然 403 的菜单 ——
    // 真正的闸是后端的 @AdminOnly()。
    if (user.value?.role === UserRole.ADMIN) {
        menu.push({
            title: t('header.systemSettings'),
            icon: 'sym_o_settings',
            to: ROUTES.ADMIN_SETTINGS.path,
            subpageNames: [],
        });
    }

    return menu;
});

const navigateBackToHome = async (): Promise<void> => {
    await $router.push('/');
};
</script>

<style scoped>
.header-navigation {
    flex: 1 1 0;
    min-width: 0;
}
.header-actions {
    flex: 0 0 auto;
}
</style>

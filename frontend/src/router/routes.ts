import { RouteRecordRaw } from 'vue-router';
import { ActionDrawerMode } from './enums';
import { routeWithLayout } from './routes-utilities';

/**
 *
 * Defines all the routes in the application.
 *
 * The name must be unique among all routes,
 * as we use it to identify the route in the application.
 *
 */
const ROUTES = {
    DASHBOARD: routeWithLayout({
        name: 'DashboardPage',
        path: '/dashboard',
        component: () => import('pages/dashboard/dashboard-page.vue'),
        layout: () => import('layouts/main-layout/main-layout.vue'),
    }),

    LOGIN: routeWithLayout({
        name: 'LoginPage',
        path: '/login',
        component: () => import('pages/account/login-page.vue'),
        layout: () => import('layouts/no-top-nav-layout.vue'),
    }),

    DATATABLE: routeWithLayout({
        name: 'DataTablePage',
        path: '/datatable',
        breadcrumbs: [{ displayName: 'breadcrumb.allData', to: undefined }],
        component: () => import('pages/data/data-table-page.vue'),
        layout: () => import('layouts/main-layout/main-layout.vue'),
    }),

    UPLOAD: routeWithLayout({
        name: 'UploadPage',
        path: '/upload',
        breadcrumbs: [{ displayName: 'breadcrumb.allUploads', to: undefined }],
        component: () => import('pages/data/upload-page.vue'),
        layout: () => import('layouts/main-layout/main-layout.vue'),
    }),

    ACTION_TEMPLATE_EDIT: {
        name: 'ActionTemplateEditLayout',
        routeName: 'ActionTemplateEdit',
    },
    ACTION_TEMPLATE_HISTORY: {
        name: 'ActionTemplateHistoryLayout',
        routeName: 'ActionTemplateHistory',
    },
    ACTION_TEMPLATE_LAUNCH: {
        name: 'ActionTemplateLaunchLayout',
        routeName: 'ActionTemplateLaunch',
    },

    ACTION: {
        name: 'ActionPageTabsLayout',
        path: '/actions',
        routeName: 'ActionPageTabsChild',
        breadcrumbs: [
            { displayName: 'breadcrumb.actions', to: '/actions' },
            { displayName: ':tab_name', to: undefined },
        ],
        component: () => import('layouts/main-layout/main-layout.vue'),
        children: [
            {
                name: 'ActionPageTabsChild',
                path: ':tab?',
                component: () => import('pages/actions/action-page.vue'),
            },
            {
                name: 'ActionTemplateEdit',
                path: 'template/:templateId/edit',
                component: () => import('pages/actions/action-page.vue'),
                meta: { drawerAction: ActionDrawerMode.ACTION_EDIT },
            },
            {
                name: 'ActionTemplateHistory',
                path: 'template/:templateId/history',
                component: () => import('pages/actions/action-page.vue'),
                meta: { drawerAction: ActionDrawerMode.ACTION_HISTORY },
            },
            {
                name: 'ActionTemplateLaunch',
                path: 'template/:templateId/launch',
                component: () => import('pages/actions/action-page.vue'),
                meta: { drawerAction: ActionDrawerMode.ACTION_LAUNCH },
            },
        ],
    },

    ANALYSIS_DETAILS: routeWithLayout({
        name: 'AnalysisDetailsPage',
        path: '/action/:id',
        breadcrumbs: [
            { displayName: 'breadcrumb.actions', to: '/actions' },
            { displayName: 'breadcrumb.executions', to: '/actions/runs' },
            { displayName: 'breadcrumb.execDetails', to: undefined },
        ],
        component: () => import('pages/actions/action-details-page.vue'),
        layout: () => import('layouts/main-layout/main-layout.vue'),
    }),

    LANDING: routeWithLayout({
        name: 'LandingPage',
        path: '/landing',
        component: () => import('pages/entry/landing-page.vue'),
        layout: () => import('layouts/main-layout/main-layout.vue'),
    }),

    PROJECTS: routeWithLayout({
        name: 'ProjectsPage',
        path: '/projects',
        breadcrumbs: [
            { displayName: 'breadcrumb.allProjects', to: '/projects' },
        ],
        component: () => import('pages/projects/projects-explorer-page.vue'),
        layout: () => import('layouts/main-layout/main-layout.vue'),
    }),

    PROJECT_DATASETS: routeWithLayout({
        name: 'ProjectDatasetsPage',
        breadcrumbs: [
            { displayName: 'breadcrumb.allProjects', to: '/projects' },
            {
                displayName: ':project_name',
                to: '/project/:projectUuid/missions',
            },
            { displayName: 'breadcrumb.datasetQuality', to: undefined },
        ],
        path: '/project/:projectUuid/datasets',
        component: () => import('pages/projects/project-datasets-page.vue'),
        layout: () => import('layouts/main-layout/main-layout.vue'),
    }),

    COLLECTION_TASK_WIZARD: routeWithLayout({
        name: 'CollectionTaskWizardPage',
        path: '/collection-tasks/new',
        breadcrumbs: [
            {
                displayName: 'breadcrumb.dataCollection',
                to: '/data-collection/tasks',
            },
            { displayName: '新建采集任务', to: undefined },
        ],
        component: () =>
            import('pages/collection/collection-task-wizard-page.vue'),
        layout: () => import('layouts/main-layout/main-layout.vue'),
    }),

    DATA_COLLECTION_TASKS: routeWithLayout({
        name: 'DataCollectionTasksPage',
        path: '/data-collection/tasks',
        breadcrumbs: [
            { displayName: 'breadcrumb.dataCollection', to: undefined },
            { displayName: '采集任务', to: undefined },
        ],
        component: () => import('pages/collection/collection-tasks-page.vue'),
        layout: () => import('layouts/main-layout/main-layout.vue'),
    }),

    MISSIONS: routeWithLayout({
        name: 'MissionsPage',
        breadcrumbs: [
            { displayName: 'breadcrumb.allProjects', to: '/projects' },
            { displayName: ':project_name', to: undefined },
        ],
        path: '/project/:projectUuid/missions',
        component: () => import('pages/projects/missions-explorer-page.vue'),
        layout: () => import('layouts/main-layout/main-layout.vue'),
    }),

    FILES: routeWithLayout({
        name: 'FilesPage',
        breadcrumbs: [
            { displayName: 'breadcrumb.allProjects', to: '/projects' },
            {
                displayName: ':project_name',
                to: '/project/:projectUuid/missions',
            },
            { displayName: ':mission_name', to: undefined },
        ],
        path: '/project/:projectUuid/mission/:missionUuid/:tab(files|actions)?',
        component: () => import('pages/projects/files-explorer-page.vue'),
        layout: () => import('layouts/main-layout/main-layout.vue'),
    }),

    FILE: routeWithLayout({
        name: 'FilePage',
        breadcrumbs: [
            { displayName: 'breadcrumb.allProjects', to: '/projects' },
            {
                displayName: ':project_name',
                to: '/project/:projectUuid/missions',
            },
            {
                displayName: ':mission_name',
                to: '/project/:projectUuid/mission/:missionUuid/files',
            },
            { displayName: ':file_name', to: undefined },
        ],
        path: '/project/:projectUuid/mission/:missionUuid/file/:file_uuid',
        component: () => import('pages/projects/file-info-page.vue'),
        layout: () => import('layouts/main-layout/main-layout.vue'),
    }),

    ERROR_404: routeWithLayout({
        name: 'Error404Page',
        path: '/:catchAll(.*)',
        component: () => import('pages/system/error-404-page.vue'),
        layout: () => import('layouts/no-top-nav-layout.vue'),
    }),

    ERROR_403: routeWithLayout({
        name: 'Error403Page',
        path: '/error-403',
        component: () => import('pages/system/error-403-page.vue'),
        layout: () => import('layouts/main-layout/main-layout.vue'),
    }),

    USER_PROFILE: routeWithLayout({
        name: 'UserProfilePage',
        path: '/user-profile',
        breadcrumbs: [{ displayName: 'breadcrumb.profile', to: undefined }],
        component: () => import('pages/account/user-profile-page.vue'),
        layout: () => import('layouts/main-layout/main-layout.vue'),
    }),

    ACCESS_GROUPS: routeWithLayout({
        breadcrumbs: [
            { displayName: 'breadcrumb.accessGroups', to: '/access-groups' },
            { displayName: ':access_groups_tab', to: undefined },
        ],
        name: 'AccessGroupsPage',
        path: '/access-groups',
        component: () => import('pages/access/access-groups-page.vue'),
        layout: () => import('layouts/main-layout/main-layout.vue'),
    }),

    ACCESS_GROUP: routeWithLayout({
        breadcrumbs: [
            { displayName: 'breadcrumb.accessGroups', to: '/access-groups' },
            {
                displayName: ':group_type',
                to: '/access-groups?tab=:group_type_tab',
            },
            { displayName: ':access_group_name', to: undefined },
        ],
        name: 'AccessGroupDetailPage',
        path: '/access-group/:uuid',
        component: () => import('pages/access/access-group-details-page.vue'),
        layout: () => import('layouts/main-layout/main-layout.vue'),
    }),

    ADMIN_SETTINGS: routeWithLayout({
        name: 'AdminSettingsPage',
        path: '/admin/settings',
        breadcrumbs: [
            { displayName: 'breadcrumb.adminSettings', to: undefined },
        ],
        component: () => import('pages/admin/admin-settings-page.vue'),
        layout: () => import('layouts/main-layout/main-layout.vue'),
    }),

    DATA_COLLECTION_EGODATA: routeWithLayout({
        name: 'EgodataStudioPage',
        path: '/data-collection/egodata',
        breadcrumbs: [
            {
                displayName: 'breadcrumb.dataCollection',
                to: '/data-collection/egodata',
            },
            { displayName: 'breadcrumb.egodata', to: undefined },
        ],
        component: () => import('pages/collection/collection-tasks-page.vue'),
        layout: () => import('layouts/main-layout/main-layout.vue'),
    }),

    DATA_COLLECTION_EGODATA_VIDEO: routeWithLayout({
        name: 'EgodataVideoPage',
        path: '/data-collection/egodata/videos',
        breadcrumbs: [
            {
                displayName: 'breadcrumb.dataCollection',
                to: '/data-collection/tasks',
            },
            { displayName: 'breadcrumb.videoProcessing', to: undefined },
        ],
        component: () => import('pages/collection/collection-tasks-page.vue'),
        layout: () => import('layouts/main-layout/main-layout.vue'),
    }),

    // 其他采集方式的入口先挂出来，工作台后续再补。
    DATA_COLLECTION_TELEOP: routeWithLayout({
        name: 'DataCollectionTeleopPage',
        path: '/data-collection/teleop',
        breadcrumbs: [
            {
                displayName: 'breadcrumb.dataCollection',
                to: '/data-collection/tasks',
            },
            { displayName: 'breadcrumb.teleop', to: undefined },
        ],
        component: () => import('pages/collection/collection-tasks-page.vue'),
        layout: () => import('layouts/main-layout/main-layout.vue'),
    }),

    DATA_COLLECTION_UMI: routeWithLayout({
        name: 'DataCollectionUmiPage',
        path: '/data-collection/umi',
        breadcrumbs: [
            {
                displayName: 'breadcrumb.dataCollection',
                to: '/data-collection/tasks',
            },
            { displayName: 'breadcrumb.umi', to: undefined },
        ],
        component: () => import('pages/collection/collection-tasks-page.vue'),
        layout: () => import('layouts/main-layout/main-layout.vue'),
    }),

    DATA_COLLECTION_MOCAP: routeWithLayout({
        name: 'DataCollectionMocapPage',
        path: '/data-collection/mocap',
        breadcrumbs: [
            {
                displayName: 'breadcrumb.dataCollection',
                to: '/data-collection/tasks',
            },
            { displayName: 'breadcrumb.mocap', to: undefined },
        ],
        component: () => import('pages/collection/collection-tasks-page.vue'),
        layout: () => import('layouts/main-layout/main-layout.vue'),
    }),

    DATA_COLLECTION_SIMULATION: routeWithLayout({
        name: 'DataCollectionSimulationPage',
        path: '/data-collection/simulation',
        breadcrumbs: [
            {
                displayName: 'breadcrumb.dataCollection',
                to: '/data-collection/tasks',
            },
            { displayName: 'breadcrumb.simulation', to: undefined },
        ],
        component: () => import('pages/collection/collection-tasks-page.vue'),
        layout: () => import('layouts/main-layout/main-layout.vue'),
    }),

    DATA_COLLECTION_OPEN_DATASETS: routeWithLayout({
        name: 'DataCollectionOpenDatasetsPage',
        path: '/data-collection/open-datasets',
        breadcrumbs: [
            {
                displayName: 'breadcrumb.dataCollection',
                to: '/data-collection/tasks',
            },
            { displayName: 'breadcrumb.openDatasets', to: undefined },
        ],
        component: () => import('pages/collection/collection-tasks-page.vue'),
        layout: () => import('layouts/main-layout/main-layout.vue'),
    }),

    DATA_COLLECTION_ALIGNMENT: routeWithLayout({
        name: 'DataCollectionAlignmentPage',
        path: '/data-collection/alignment',
        breadcrumbs: [
            {
                displayName: 'breadcrumb.dataCollection',
                to: '/data-collection/tasks',
            },
            { displayName: 'breadcrumb.alignment', to: undefined },
        ],
        component: () => import('pages/collection/collection-tasks-page.vue'),
        layout: () => import('layouts/main-layout/main-layout.vue'),
    }),

    ROBOT_DATA_STUDIO: routeWithLayout({
        name: 'RobotDataStudioPage',
        path: '/robot-data-studio',
        breadcrumbs: [
            {
                displayName: 'breadcrumb.datasetQuality',
                to: '/robot-data-studio',
            },
        ],
        component: () => import('pages/quality/robot-data-studio-page.vue'),
        layout: () => import('layouts/main-layout/main-layout.vue'),
    }),

    ROBOT_DATA_STUDIO_REACT: routeWithLayout({
        name: 'RobotDataStudioReactPage',
        path: '/robot-data-studio/react',
        breadcrumbs: [
            {
                displayName: 'breadcrumb.datasetQuality',
                to: '/robot-data-studio',
            },
        ],
        component: () => import('pages/quality/robot-data-studio-page.vue'),
        layout: () => import('layouts/main-layout/main-layout.vue'),
    }),

    ROBOT_DATA_STUDIO_VUE: routeWithLayout({
        name: 'RobotDataStudioVuePage',
        path: '/robot-data-studio/vue',
        breadcrumbs: [
            {
                displayName: 'breadcrumb.datasetQuality',
                to: '/robot-data-studio',
            },
        ],
        component: () => import('pages/quality/robot-data-studio-page.vue'),
        layout: () => import('layouts/main-layout/main-layout.vue'),
    }),

    ROBOT_DATA_STUDIO_VLM: routeWithLayout({
        name: 'RobotDataStudioVlmPage',
        path: '/robot-data-studio/vlm',
        breadcrumbs: [
            {
                displayName: 'breadcrumb.datasetQuality',
                to: '/robot-data-studio',
            },
            { displayName: 'breadcrumb.vlmSettings', to: undefined },
        ],
        component: () => import('pages/quality/robot-data-studio-page.vue'),
        layout: () => import('layouts/main-layout/main-layout.vue'),
    }),

    ROBOT_DATA_STUDIO_IMPORT: routeWithLayout({
        name: 'RobotDataStudioImportPage',
        path: '/robot-data-studio/import',
        breadcrumbs: [
            {
                displayName: 'breadcrumb.datasetQuality',
                to: '/robot-data-studio',
            },
            { displayName: 'breadcrumb.importDataset', to: undefined },
        ],
        component: () => import('pages/quality/robot-data-studio-page.vue'),
        layout: () => import('layouts/main-layout/main-layout.vue'),
    }),

    SPARK_STUDIO: routeWithLayout({
        name: 'SparkStudioPage',
        path: '/spark-studio',
        breadcrumbs: [
            { displayName: 'breadcrumb.sceneVisualization', to: undefined },
        ],
        component: () => import('pages/studios/spark-studio-page.vue'),
        layout: () => import('layouts/main-layout/main-layout.vue'),
    }),

    // 路径必须避开 /classroom/ —— 那个前缀被 nginx 直接反代给课堂应用, 不经过主站 SPA
    CLASSROOM_STUDIO: routeWithLayout({
        name: 'ClassroomStudioPage',
        path: '/classroom-studio',
        breadcrumbs: [
            { displayName: 'breadcrumb.classroomStudio', to: undefined },
        ],
        component: () => import('pages/studios/classroom-studio-page.vue'),
        layout: () => import('layouts/main-layout/main-layout.vue'),
    }),

    WORLD_MODEL: routeWithLayout({
        name: 'WorldModelPage',
        path: '/world-model',
        breadcrumbs: [
            { displayName: 'breadcrumb.modelTraining', to: undefined },
        ],
        component: () => import('pages/studios/world-model-page.vue'),
        layout: () => import('layouts/main-layout/main-layout.vue'),
    }),

    STREAM_MONITOR: routeWithLayout({
        name: 'StreamMonitorPage',
        path: '/stream-monitor',
        breadcrumbs: [
            { displayName: 'breadcrumb.streamMonitor', to: '/stream-monitor' },
        ],
        component: () => import('pages/monitoring/stream-monitor-page.vue'),
        layout: () => import('layouts/main-layout/main-layout.vue'),
    }),

    ABOUT: routeWithLayout({
        name: 'AboutPage',
        path: '/about',
        breadcrumbs: [{ displayName: 'breadcrumb.about', to: undefined }],
        component: () => import('pages/system/about-page.vue'),
        layout: () => import('layouts/main-layout/main-layout.vue'),
    }),

    HOME: routeWithLayout({
        name: 'HomePage',
        path: '/',
        component: () => import('pages/entry/index-page.vue'),
        layout: () => import('layouts/main-layout/main-layout.vue'),
    }),
};

// Routes that can be accessed without being logged in
export const PUBLIC_ROUTES: RouteRecordRaw[] = [
    ROUTES.LOGIN,
    ROUTES.HOME,
    ROUTES.ERROR_404,
    ROUTES.ERROR_403,
];

// check if all routes have unique names
const routeNames = Object.values(ROUTES).map((route) => route.name);
if (new Set(routeNames).size !== routeNames.length) {
    throw new Error('Route names must be unique');
}

export default ROUTES;

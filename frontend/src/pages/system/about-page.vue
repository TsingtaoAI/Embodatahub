<template>
    <q-page class="about-page">
        <div class="q-pa-xl" style="max-width: 900px; margin: 0 auto">
            <!-- 项目信息 -->
            <q-card flat bordered class="q-mb-lg">
                <q-card-section>
                    <div class="text-h4 q-mb-md">Embodatahub</div>
                    <div class="text-subtitle1 text-grey-7 q-mb-md">
                        {{ $t('about.subtitle') }}
                    </div>
                    <q-separator class="q-mb-md" />
                    <div class="row q-col-gutter-md">
                        <div class="col-6">
                            <div class="text-caption text-grey">{{ $t('action.version') }}</div>
                            <div>v0.59.0</div>
                        </div>
                        <div class="col-6">
                            <div class="text-caption text-grey">{{ $t('about.licenses') }}</div>
                            <div>MIT License</div>
                        </div>
                    </div>
                </q-card-section>
            </q-card>

            <!-- 核心开源项目 -->
            <q-card flat bordered class="q-mb-lg">
                <q-card-section>
                    <div class="text-h5 q-mb-sm">{{ $t('about.acknowledgements') }}</div>
                    <div class="text-body2 text-grey-7 q-mb-md">
                        {{ $t('about.ackIntro') }}
                    </div>
                </q-card-section>

                <q-separator />

                <q-list separator>
                    <q-item
                        v-for="project in openSourceProjects"
                        :key="project.name"
                        clickable
                        :href="project.url"
                        target="_blank"
                    >
                        <q-item-section>
                            <q-item-label class="text-weight-medium">{{
                                project.name
                            }}</q-item-label>
                            <q-item-label caption>
                                {{ project.description }}
                            </q-item-label>
                        </q-item-section>
                        <q-item-section side top>
                            <q-badge
                                :label="project.license"
                                outline
                                color="grey-7"
                            />
                        </q-item-section>
                    </q-item>
                </q-list>
            </q-card>

            <!-- 第三方依赖声明 -->
            <q-card flat bordered>
                <q-card-section>
                    <div class="text-h5 q-mb-sm">{{ $t('about.thirdPartyDeps') }}</div>
                    <div class="text-body2 text-grey-7 q-mb-md">
                        {{ $t('about.licensesIntro') }}
                    </div>
                </q-card-section>

                <q-separator />

                <q-expansion-item
                    v-for="(group, license) in groupedLicenses"
                    :key="license"
                    :label="`${license}`"
                    :caption="$t('about.projectCount', { n: group.length })"
                    header-class="text-weight-medium"
                >
                    <q-card>
                        <q-list separator dense>
                            <q-item
                                v-for="item in group"
                                :key="item.name"
                                dense
                            >
                                <q-item-section>
                                    <q-item-label class="text-body2">{{
                                        item.name
                                    }}</q-item-label>
                                    <q-item-label
                                        v-if="item.url"
                                        caption
                                        class="text-caption"
                                    >
                                        <a
                                            :href="item.url"
                                            target="_blank"
                                            class="text-grey"
                                            >{{ item.url }}</a
                                        >
                                    </q-item-label>
                                </q-item-section>
                                <q-item-section
                                    v-if="item.author"
                                    side
                                    class="text-caption text-grey"
                                >
                                    {{ item.author }}
                                </q-item-section>
                            </q-item>
                        </q-list>
                    </q-card>
                </q-expansion-item>
            </q-card>
        </div>
    </q-page>
</template>

<script setup lang="ts">
interface OpenSourceProject {
    name: string;
    description: string;
    url: string;
    license: string;
}

interface DependencyItem {
    name: string;
    license: string;
    url?: string;
    author?: string;
}

const openSourceProjects = computed<OpenSourceProject[]>(() => [
    {
        name: t('about.name.rslstudio'),
        description: t('about.dep.rslstudio'),
        url: 'https://github.com/leggedrobotics/GrandTourDatasets',
        license: 'MIT',
    },
    {
        name: 'Robot Data Studio',
        description: t('about.dep.rds'),
        url: 'https://github.com/Peter-cuhk/robot-data-studio',
        license: 'Apache-2.0',
    },
    {
        name: 'NestJS',
        description: t('about.dep.nestjs'),
        url: 'https://nestjs.com/',
        license: 'MIT',
    },
    {
        name: 'Quasar Framework',
        description: t('about.dep.quasar'),
        url: 'https://quasar.dev/',
        license: 'MIT',
    },
    {
        name: 'FastAPI',
        description: t('about.dep.fastapi'),
        url: 'https://fastapi.tiangolo.com/',
        license: 'MIT',
    },
    {
        name: 'Rerun',
        description: t('about.dep.rerun'),
        url: 'https://rerun.io/',
        license: 'MIT',
    },
    {
        name: 'PostgreSQL',
        description: t('about.dep.postgresql'),
        url: 'https://www.postgresql.org/',
        license: 'PostgreSQL',
    },
    {
        name: 'Redis',
        description: t('about.dep.redis'),
        url: 'https://redis.io/',
        license: 'BSD-3-Clause',
    },
    {
        name: 'SeaweedFS',
        description: t('about.dep.seaweedfs'),
        url: 'https://github.com/seaweedfs/seaweedfs',
        license: 'Apache-2.0',
    },
    {
        name: 'Vue 3',
        description: t('about.dep.vue'),
        url: 'https://vuejs.org/',
        license: 'MIT',
    },
    {
        name: 'Pinocchio',
        description: t('about.dep.pinocchio'),
        url: 'https://stack-of-tasks.github.io/pinocchio/',
        license: 'BSD-2-Clause',
    },

    // ── 新增：3D 视觉与模型训练 ─────────────────────
    {
        name: 'Spark 2.0 (World Labs)',
        description: t('about.dep.spark'),
        url: 'https://github.com/sparkjsdev/spark',
        license: 'MIT',
    },
    {
        name: 'Three.js',
        description: t('about.dep.threejs'),
        url: 'https://threejs.org/',
        license: 'MIT',
    },
    {
        name: 'gsplat (nerfstudio-project)',
        description: t('about.dep.gsplat'),
        url: 'https://github.com/nerfstudio-project/gsplat',
        license: 'MIT',
    },
    {
        name: 'PyTorch',
        description: t('about.dep.pytorch'),
        url: 'https://pytorch.org/',
        license: 'BSD',
    },
    {
        name: 'Project Lyra (NVIDIA)',
        description: t('about.dep.lyra'),
        url: 'https://github.com/nv-tlabs/lyra',
        license: 'Apache-2.0',
    },
    {
        name: 'COLMAP',
        description: t('about.dep.colmap'),
        url: 'https://colmap.github.io/',
        license: 'BSD-3-Clause',
    },
    {
        name: 'TorchVision',
        description: t('about.dep.torchvision'),
        url: 'https://github.com/pytorch/vision',
        license: 'BSD',
    },
    {
        name: 'OpenCV',
        description: t('about.dep.opencv'),
        url: 'https://opencv.org/',
        license: 'Apache-2.0',
    },
]);

// 关键依赖分类
const dependencies: DependencyItem[] = [
    // 前端
    { name: 'Vue 3', license: 'MIT', url: 'https://vuejs.org/' },
    { name: 'Vue Router', license: 'MIT', url: 'https://router.vuejs.org/' },
    { name: 'Quasar', license: 'MIT', url: 'https://quasar.dev/' },
    { name: 'Vite', license: 'MIT', url: 'https://vitejs.dev/' },
    { name: 'TypeScript', license: 'Apache-2.0', url: 'https://www.typescriptlang.org/' },
    { name: 'ESLint', license: 'MIT', url: 'https://eslint.org/' },
    { name: 'Prettier', license: 'MIT', url: 'https://prettier.io/' },

    // 后端
    { name: 'NestJS', license: 'MIT', url: 'https://nestjs.com/' },
    { name: 'TypeORM', license: 'MIT', url: 'https://typeorm.io/' },
    { name: 'GraphQL', license: 'MIT', url: 'https://graphql.org/' },
    { name: 'RxJS', license: 'Apache-2.0', url: 'https://rxjs.dev/' },
    { name: 'bcrypt', license: 'MIT' },
    { name: 'Passport', license: 'MIT', url: 'https://www.passportjs.org/' },

    // Python
    { name: 'FastAPI', license: 'MIT', url: 'https://fastapi.tiangolo.com/' },
    { name: 'Uvicorn', license: 'BSD-3-Clause', url: 'https://www.uvicorn.org/' },
    { name: 'Rerun SDK', license: 'MIT', url: 'https://rerun.io/' },
    { name: 'H5py', license: 'BSD-3-Clause', url: 'https://www.h5py.org/' },
    { name: 'PyArrow', license: 'Apache-2.0', url: 'https://arrow.apache.org/' },
    { name: 'Zarr', license: 'MIT', url: 'https://zarr.dev/' },
    { name: 'NumPy', license: 'BSD-3-Clause', url: 'https://numpy.org/' },
    { name: 'Pydantic', license: 'MIT', url: 'https://pydantic.dev/' },
    { name: 'Pytest', license: 'MIT', url: 'https://pytest.org/' },

    // 3D 可视化与模型训练（新增）
    { name: '@sparkjsdev/spark', license: 'MIT', url: 'https://github.com/sparkjsdev/spark' },
    { name: 'Three.js', license: 'MIT', url: 'https://threejs.org/' },
    { name: 'gsplat', license: 'MIT', url: 'https://github.com/nerfstudio-project/gsplat' },
    { name: 'PyTorch', license: 'BSD', url: 'https://pytorch.org/' },
    { name: 'torchvision', license: 'BSD', url: 'https://github.com/pytorch/vision' },
    { name: 'OpenCV', license: 'Apache-2.0', url: 'https://opencv.org/' },
    { name: 'Ninja', license: 'Apache-2.0', url: 'https://ninja-build.org/' },
    { name: 'TensorBoard', license: 'Apache-2.0', url: 'https://www.tensorflow.org/tensorboard' },
    { name: 'Colmap', license: 'BSD-3-Clause', url: 'https://colmap.github.io/' },
    { name: 'Project Lyra', license: 'Apache-2.0', url: 'https://github.com/nv-tlabs/lyra' },

    // 基础设施
    { name: 'PostgreSQL', license: 'PostgreSQL', url: 'https://www.postgresql.org/' },
    { name: 'Redis', license: 'BSD-3-Clause', url: 'https://redis.io/' },
    { name: 'SeaweedFS', license: 'Apache-2.0', url: 'https://github.com/seaweedfs/seaweedfs' },
    { name: 'Docker', license: 'Apache-2.0', url: 'https://www.docker.com/' },
    { name: 'Nginx', license: 'BSD-2-Clause', url: 'https://nginx.org/' },
    { name: 'Grafana', license: 'AGPL-3.0', url: 'https://grafana.com/' },
    { name: 'Prometheus', license: 'Apache-2.0', url: 'https://prometheus.io/' },
];

const groupedLicenses = computed(() => {
    const groups: Record<string, DependencyItem[]> = {};
    for (const dep of dependencies) {
        const key = dep.license;
        if (!groups[key]) groups[key] = [];
        groups[key].push(dep);
    }
    // Sort by license name
    const sorted: Record<string, DependencyItem[]> = {};
    for (const key of Object.keys(groups).sort()) {
        sorted[key] = groups[key];
    }
    return sorted;
});

import { useI18n } from 'vue-i18n';
import { computed } from 'vue';
const { t } = useI18n();

</script>

<style scoped>
.about-page {
    background: var(--q-background, #f5f5f5);
    min-height: 100%;
}

a {
    text-decoration: none;
}
a:hover {
    text-decoration: underline;
}
</style>

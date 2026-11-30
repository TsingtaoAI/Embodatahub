<template>
    <q-page class="dc-placeholder-page">
        <div class="dc-wrap">
            <div class="text-h4">{{ $t(spec.title) }}</div>
            <div class="text-subtitle1 text-grey-7 q-mt-sm dc-intro">
                {{ $t(spec.intro) }}
            </div>

            <q-card flat bordered class="q-mt-lg">
                <q-card-section>
                    <div class="row items-center q-gutter-sm q-mb-md">
                        <q-badge
                            outline
                            color="orange-8"
                            :label="$t('dataCollection.placeholder.status')"
                        />
                        <span class="text-body2 text-grey-7">
                            {{ $t('dataCollection.placeholder.note') }}
                        </span>
                    </div>

                    <div class="text-subtitle2 q-mb-sm">
                        {{ $t('dataCollection.placeholder.capabilities') }}
                    </div>
                    <q-list dense>
                        <q-item
                            v-for="key in spec.capabilities"
                            :key="key"
                            class="q-px-none"
                        >
                            <q-item-section avatar style="min-width: 28px">
                                <q-icon
                                    name="sym_o_radio_button_unchecked"
                                    color="grey-5"
                                    size="18px"
                                />
                            </q-item-section>
                            <q-item-section>{{ $t(key) }}</q-item-section>
                        </q-item>
                    </q-list>
                </q-card-section>
            </q-card>

            <div class="text-caption text-grey-6 q-mt-md">
                {{ $t('dataCollection.placeholder.footnote') }}
            </div>
        </div>
    </q-page>
</template>

<script setup lang="ts">
import { computed } from 'vue';
import { useRoute } from 'vue-router';

interface CollectionSpec {
    title: string;
    intro: string;
    capabilities: string[];
}

// 一个占位页承载所有「已挂菜单、工作台未做」的采集方式，按路由名取文案。
const SPECS: Record<string, CollectionSpec> = {
    DataCollectionTeleopPage: {
        title: 'header.teleop',
        intro: 'dataCollection.teleop.intro',
        capabilities: [
            'dataCollection.teleop.cap1',
            'dataCollection.teleop.cap2',
            'dataCollection.teleop.cap3',
        ],
    },
    DataCollectionUmiPage: {
        title: 'header.umi',
        intro: 'dataCollection.umi.intro',
        capabilities: [
            'dataCollection.umi.cap1',
            'dataCollection.umi.cap2',
            'dataCollection.umi.cap3',
        ],
    },
    DataCollectionMocapPage: {
        title: 'header.mocap',
        intro: 'dataCollection.mocap.intro',
        capabilities: [
            'dataCollection.mocap.cap1',
            'dataCollection.mocap.cap2',
            'dataCollection.mocap.cap3',
        ],
    },
    DataCollectionSimulationPage: {
        title: 'header.simulation',
        intro: 'dataCollection.simulation.intro',
        capabilities: [
            'dataCollection.simulation.cap1',
            'dataCollection.simulation.cap2',
            'dataCollection.simulation.cap3',
        ],
    },
    DataCollectionOpenDatasetsPage: {
        title: 'header.openDatasets',
        intro: 'dataCollection.openDatasets.intro',
        capabilities: [
            'dataCollection.openDatasets.cap1',
            'dataCollection.openDatasets.cap2',
            'dataCollection.openDatasets.cap3',
        ],
    },
};

const route = useRoute();
const spec = computed<CollectionSpec>(
    () =>
        SPECS[route.name as string] ?? SPECS.DataCollectionTeleopPage,
);
</script>

<style scoped>
.dc-placeholder-page {
    padding: 32px 32px 48px;
}

.dc-wrap {
    max-width: 1200px;
    margin: 0 auto;
}

.dc-intro {
    max-width: 78em;
    line-height: 1.6;
}
</style>

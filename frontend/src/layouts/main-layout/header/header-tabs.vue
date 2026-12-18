<template>
    <q-tabs inline-label align="left" class="height-xxl header-tabs">
        <!-- Mobile menu button -->
        <q-route-tab
            v-show="$q.screen.lt.lg"
            key="menu"
            no-caps
            class="q-py-none q-px-sm q-mx-sm text-secondary"
            :label="$t('layout.menu')"
            icon="sym_o_menu"
        >
            <q-menu auto-close style="width: 280px">
                <q-list>
                    <template v-for="item in mainMenu" :key="item.title">
                        <!-- Items with children (dropdown) -->
                        <q-item v-if="item.children" v-close-popup clickable>
                            <q-item-section avatar>
                                <q-icon :name="item.icon" style="font-weight: bold" />
                            </q-item-section>
                            <q-item-section>
                                <q-item-label>{{ item.title }}</q-item-label>
                            </q-item-section>
                            <q-item-section side>
                                <q-icon name="sym_o_chevron_right" />
                            </q-item-section>
                            <q-menu auto-close anchor="top end" self="top start">
                                <q-list>
                                    <q-item
                                        v-for="child in item.children"
                                        :key="child.title"
                                        clickable
                                        :to="child.external ? undefined : child.to"
                                        @click="() => child.external && openExternal(child.to)"
                                    >
                                        <q-item-section>
                                            <q-item-label>{{ child.title }}</q-item-label>
                                        </q-item-section>
                                    </q-item>
                                </q-list>
                            </q-menu>
                        </q-item>
                        <!-- Regular items -->
                        <q-item v-else clickable :to="item.to">
                            <q-item-section avatar>
                                <q-icon :name="item.icon" style="font-weight: bold" />
                            </q-item-section>
                            <q-item-section>
                                <q-item-label>{{ item.title }}</q-item-label>
                            </q-item-section>
                        </q-item>
                    </template>
                </q-list>
            </q-menu>
        </q-route-tab>

        <!-- Desktop tabs -->
        <template v-for="item in mainMenu" :key="item.title">
            <!-- Items with children (dropdown) -->
            <q-btn
                v-if="item.children"
                v-show="$q.screen.gt.md"
                no-caps
                flat
                dense
                class="q-py-none q-px-sm q-mx-sm text-secondary header-dropdown-btn"
                :class="{ 'header-dropdown-active': path === item.to }"
                :label="item.title"
                :icon="item.icon"
                icon-right="sym_o_arrow_drop_down"
            >
                <q-menu auto-close anchor="bottom left" self="top left">
                    <q-list style="min-width: 180px">
                        <q-item
                            v-for="child in item.children"
                            :key="child.title"
                            clickable
                            :to="child.external ? undefined : child.to"
                            :active="!child.external && route.path === child.to"
                            @click="() => child.external && openExternal(child.to)"
                        >
                            <q-item-section>
                                <q-item-label>{{ child.title }}</q-item-label>
                            </q-item-section>
                        </q-item>
                    </q-list>
                </q-menu>
            </q-btn>
            <!-- Regular route tab -->
            <q-route-tab
                v-else
                v-show="$q.screen.gt.md"
                no-caps
                class="q-py-none q-px-sm q-mx-sm text-secondary"
                :class="{ 'q-tab--active': path === item.to }"
                :label="item.title"
                :to="item.to"
                :icon="item.icon"
            />
        </template>
    </q-tabs>
</template>

<script setup lang="ts">
import { computed } from 'vue';
import { useRoute } from 'vue-router';

export interface MainMenuItem {
    title: string;
    to?: string;
    icon?: string;
    subpageNames?: string[];
    /** 子应用外部链接：不在 SPA 内路由，点开新标签 */
    external?: boolean;
}

export interface MainMenu {
    title: string;
    to: string;
    icon: string;
    subpageNames: string[];
    children?: MainMenuItem[];
}

const { mainMenu } = defineProps<{ mainMenu: MainMenu[] }>();

const route = useRoute();
const path = computed(() => {
    const nameWithPostfix = `${route.name as string}Layout`;
    const menuItem = mainMenu.find((item) =>
        item.subpageNames.includes(nameWithPostfix),
    );
    return menuItem?.to ?? route.path;
});

function openExternal(url?: string): void {
    if (url) window.open(url, '_blank', 'noopener');
}
</script>

<style scoped>
.header-tabs :deep(.q-tabs__content) {
    gap: 4px;
}
.header-tabs :deep(.q-tab) {
    flex: 0 0 auto;
}
.header-dropdown-btn {
    flex: 0 0 auto;
    white-space: nowrap;
    border-radius: 0;
    min-height: 48px;
    text-transform: none;
    font-size: 14px;
    font-weight: 500;
    position: relative;
    transition: color 0.2s;
}
.header-dropdown-btn :deep(.q-btn__content) {
    flex-wrap: nowrap;
}
.header-dropdown-btn:hover {
    color: #1976d2;
}
.header-dropdown-active {
    color: #1976d2;
}
.header-dropdown-active::after {
    content: '';
    position: absolute;
    bottom: 0;
    left: 4px;
    right: 4px;
    height: 2px;
    background: #1976d2;
    border-radius: 1px 1px 0 0;
}
</style>

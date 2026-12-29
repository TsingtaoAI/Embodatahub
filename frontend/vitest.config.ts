import vue from '@vitejs/plugin-vue';
import { fileURLToPath, URL } from 'node:url';
import { defineConfig } from 'vitest/config';

export default defineConfig({
    plugins: [vue()],
    resolve: {
        alias: {
            src: fileURLToPath(new URL('./src', import.meta.url)),
            app: fileURLToPath(new URL('.', import.meta.url)),
            pages: fileURLToPath(new URL('./src/pages', import.meta.url)),
            components: fileURLToPath(
                new URL('./src/components', import.meta.url),
            ),
            layouts: fileURLToPath(new URL('./src/layouts', import.meta.url)),
            boot: fileURLToPath(new URL('./src/boot', import.meta.url)),
            assets: fileURLToPath(new URL('./src/assets', import.meta.url)),
            '@rslstudio/api-dto': fileURLToPath(
                new URL('../packages/api-dto/src', import.meta.url),
            ),
        },
    },
    test: {
        environment: 'jsdom',
        globals: true,
    },
});

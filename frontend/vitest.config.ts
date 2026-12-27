import vue from '@vitejs/plugin-vue';
import { fileURLToPath, URL } from 'node:url';
import { defineConfig } from 'vitest/config';

export default defineConfig({
    plugins: [vue()],
    resolve: {
        alias: {
            src: fileURLToPath(new URL('./src', import.meta.url)),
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

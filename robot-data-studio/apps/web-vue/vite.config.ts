import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig(({ command }) => {
  const buildBase = process.env.RDS_WEB_BASE || '/rds-vue-preview/'
  if (!['/rds-vue-preview/', '/rds-app/'].includes(buildBase)) {
    throw new Error(`Unsupported RDS_WEB_BASE: ${buildBase}`)
  }
  return {
    plugins: [vue()],
    resolve: {
      dedupe: ['vue'],
    },
    test: {
      testTimeout: 20000,
      server: {
        deps: {
          inline: [/antdv-next/, /@v-c\//, /@vueuse\//],
        },
      },
    },
    base: command === 'build' || process.env.RDS_WEB_BASE ? buildBase : '/',
    server: {
      port: 15174,
      strictPort: true,
      headers: {
        'Cross-Origin-Opener-Policy': 'same-origin',
        'Cross-Origin-Embedder-Policy': 'credentialless',
      },
      proxy: {
        '/auth/refresh-token': {
          target: process.env.RSLSTUDIO_API_URL || 'http://127.0.0.1:3000',
        },
        '/rds-app/api': {
          target: process.env.RDS_BACKEND_URL || 'http://127.0.0.1:8000',
          rewrite: (path) => path.replace(/^\/rds-app\/api/, '/api'),
          configure(proxy) {
            proxy.on('proxyRes', (response) => {
              response.headers['Cross-Origin-Resource-Policy'] = 'cross-origin'
            })
          },
        },
        '/api': {
          target: process.env.RDS_BACKEND_URL || 'http://127.0.0.1:8000',
          configure(proxy) {
            proxy.on('proxyRes', (response) => {
              response.headers['Cross-Origin-Resource-Policy'] = 'cross-origin'
            })
          },
        },
      },
    },
    build: {
      outDir: process.env.RDS_WEB_OUT_DIR || `dist/${buildBase.slice(1, -1)}`,
    },
  }
})

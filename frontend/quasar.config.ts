// Configuration for your app
// https://v2.quasar.dev/quasar-cli-vite/quasar-config-file

// @ts-ignore
import { defineConfig } from '#q-app/wrappers';

import type { IncomingMessage } from 'node:http';
import path from 'node:path';
import { nodePolyfills } from 'vite-plugin-node-polyfills';

// eslint-disable-next-line @typescript-eslint/no-unsafe-call
export default defineConfig((/* ctx */) => {
    return {
        // https://v2.quasar.dev/quasar-cli-vite/prefetch-feature
        // preFetch: true,

        // app boot file (/src/boot)
        // --> boot files are part of "main.js"
        // https://v2.quasar.dev/quasar-cli-vite/boot-files
        boot: ['i18n', 'router', 'query', 'wasm-polyfill'],

        // https://v2.quasar.dev/quasar-cli-vite/quasar-config-js#css
        css: ['app.scss'],

        // https://github.com/quasarframework/quasar/tree/dev/extras
        extras: [
            // 'ionicons-v4',
            // 'mdi-v7',
            // 'fontawesome-v6',
            // 'eva-icons',
            // 'themify',
            // 'line-awesome',
            // 'roboto-font-latin-ext', // this or either 'roboto-font', NEVER both!
            // 'roboto-font', // optional, you are not bound to it
            // 'material-symbols-outlined',
        ],

        build: {
            alias: {
                // eslint-disable-next-line @typescript-eslint/naming-convention
                '@rslstudio/shared': path.resolve(
                    __dirname,
                    '../packages/shared/src',
                ),
                // eslint-disable-next-line @typescript-eslint/naming-convention
                '@rslstudio/api-dto': path.resolve(
                    __dirname,
                    '../packages/api-dto/src',
                ),
                // eslint-disable-next-line @typescript-eslint/naming-convention
                '@rslstudio/validation': path.resolve(
                    __dirname,
                    '../packages/validation/src',
                ),
                // Use frontend-safe validation (no @nestjs dependencies)
                // eslint-disable-next-line @typescript-eslint/naming-convention
                '@rslstudio/validation/frontend': path.resolve(
                    __dirname,
                    '../packages/validation/src/frontend.ts',
                ),
                // eslint-disable-next-line @typescript-eslint/naming-convention
                '@rslstudio/backend-common': path.resolve(
                    __dirname,
                    '../packages/backend-common/src',
                ),
                // Alias to resolve class-transformer/storage issue
                // eslint-disable-next-line @typescript-eslint/naming-convention
                'class-transformer/storage': path.resolve(
                    __dirname,
                    '../node_modules/class-transformer',
                ),
            },

            typescript: {
                strict: true,
                vueShim: true,
                // eslint-disable-next-line @typescript-eslint/no-explicit-any
                extendTsConfig(tsConfig: any) {
                    // eslint-disable-next-line @typescript-eslint/no-unsafe-member-access
                    if (tsConfig.compilerOptions === undefined) return;
                    // eslint-disable-next-line @typescript-eslint/no-unsafe-member-access
                    tsConfig.compilerOptions.experimentalDecorators = true;
                },
            },

            vueRouterMode: 'history', // available values: 'hash', 'history'
            // vueRouterBase,
            // vueDevtools,
            // vueOptionsAPI: false,

            // rebuildCache: true, // rebuilds Vite/linter/etc cache on startup

            // publicPath: '/',
            // analyze: true,
            // rawDefine: {}
            // ignorePublicFolder: true,
            // minify: false,
            // polyfillModulePreload: true,
            // distDir

            // eslint-disable-next-line @typescript-eslint/no-explicit-any
            extendViteConf(viteConfig: any) {
                // eslint-disable-next-line @typescript-eslint/no-unsafe-member-access
                viteConfig.envDir = path.resolve(__dirname, '..');
                // eslint-disable-next-line @typescript-eslint/no-unsafe-member-access
                viteConfig.envPrefix = ['VITE_', 'BACKEND_URL'];
                // ========== 新增这2行，放在最前面 ==========
                viteConfig.server = viteConfig.server ?? {};
                viteConfig.server.allowedHosts = true;
                // =========================================
                // eslint-disable-next-line @typescript-eslint/no-unsafe-assignment, @typescript-eslint/no-unsafe-member-access
                viteConfig.optimizeDeps = viteConfig.optimizeDeps ?? {};
                // Rebuild the optimizer cache on dev startup. The frontend shares a
                // persistent node_modules volume with bind-mounted workspace packages,
                // so its cached package paths can outlive the installed package version.
                viteConfig.optimizeDeps.force = true;
                // eslint-disable-next-line @typescript-eslint/no-unsafe-assignment, @typescript-eslint/no-unsafe-member-access
                viteConfig.optimizeDeps.include =
                    // eslint-disable-next-line @typescript-eslint/no-unsafe-member-access
                    viteConfig.optimizeDeps.include ?? [];

                // FIX: Use the VALID package names
                // eslint-disable-next-line @typescript-eslint/no-unsafe-call, @typescript-eslint/no-unsafe-member-access
                viteConfig.optimizeDeps.include.push(
                    '@foxglove/rosmsg',
                    '@foxglove/rosmsg-serialization', // ROS 1
                    '@foxglove/rosmsg2-serialization', // ROS 2 (CDR)
                    '@mcap/core',
                    'fzstd',
                );

                // eslint-disable-next-line @typescript-eslint/no-unsafe-assignment, @typescript-eslint/no-unsafe-member-access
                viteConfig.optimizeDeps.exclude =
                    // eslint-disable-next-line @typescript-eslint/no-unsafe-member-access
                    viteConfig.optimizeDeps.exclude ?? [];
                // eslint-disable-next-line @typescript-eslint/no-unsafe-call, @typescript-eslint/no-unsafe-member-access
                viteConfig.optimizeDeps.exclude.push(
                    '@rslstudio/shared',
                    '@rslstudio/api-dto',
                    '@rslstudio/validation',
                    '@rslstudio/validation/frontend',
                    '@rslstudio/backend-common',
                    // Exclude problematic paths
                    'class-transformer/storage',
                );

                // Add validation/frontend alias for runtime resolution
                // eslint-disable-next-line @typescript-eslint/no-unsafe-assignment, @typescript-eslint/no-unsafe-member-access
                viteConfig.resolve = viteConfig.resolve ?? {};
                // eslint-disable-next-line @typescript-eslint/no-unsafe-assignment, @typescript-eslint/no-unsafe-member-access
                viteConfig.resolve.alias = viteConfig.resolve.alias ?? {};
                viteConfig.resolve.dedupe = ['vue', '@tanstack/vue-query'];
                // eslint-disable-next-line @typescript-eslint/no-unsafe-member-access
                viteConfig.resolve.alias['@rslstudio/validation/frontend'] =
                    path.resolve(
                        __dirname,
                        '../packages/validation/src/frontend.ts',
                    );
            },
            // viteVuePluginOptions: {},

            vitePlugins: [
                [
                    nodePolyfills,
                    {
                        globals: { global: true, Buffer: true, process: true },
                        protocolImports: true,
                    },
                ],
            ],
        },

        // Full list of options: https://v2.quasar.dev/quasar-cli-vite/quasar-config-js#devServer
        devServer: {
            https: false,
            open: false, // Don't auto-open browser in Docker
            host: '0.0.0.0', // Bind to all interfaces for Docker
            headers: {
                'Cross-Origin-Opener-Policy': 'same-origin',
                'Cross-Origin-Embedder-Policy': 'credentialless',
            },
            hmr: {
                // Use the client host for HMR WebSocket connection
                clientPort: 8003,
            },
            proxy: {
                '^/rds-api/': {
                    target:
                        process.env.RDS_BACKEND_PROXY_TARGET ??
                        'http://localhost:8005',
                    changeOrigin: false,
                    rewrite: (path: string) => path.replace(/^\/rds-api/, ''),
                },
                // 将同源 API 请求代理转发到本地后端
                // 覆盖所有后端 NestJS 路由
                // bypass: 浏览器页面导航（Accept: text/html）返回 index.html，
                //         避免刷新页面时缺少版本头导致 426 错误
                '^/(api|auth|graphql|swagger|\.well-known|user|files|projects|oldProject|mission|missions|topic|tag|category|actions|worker|templates|hooks|triggers|integrations|access|rds|metrics)(/|\\?|$)':
                    {
                        target:
                            process.env.API_PROXY_TARGET ??
                            'http://localhost:3000',
                        changeOrigin: false,
                        bypass(request: IncomingMessage) {
                            const accept = request.headers.accept || '';
                            if (accept.includes('text/html')) {
                                return '/index.html';
                            }
                        },
                    },
                // 将 Fake OAuth 代理转发（仅 oauth 路径，login 由前端路由处理）
                '^/oauth': {
                    target:
                        process.env.OAUTH_PROXY_TARGET ??
                        'http://localhost:5000',
                    changeOrigin: true,
                },
            },
        },

        // https://v2.quasar.dev/quasar-cli-vite/quasar-config-js#framework
        framework: {
            config: {},

            iconSet: 'material-symbols-outlined',
            // lang is set dynamically in boot/i18n.ts

            // For special cases outside of where the auto-import strategy can have an impact
            // (like functional components as one of the examples),
            // you can manually specify Quasar components/directives to be available everywhere:
            //
            // components: [],
            // directives: [],

            // Quasar plugins
            plugins: ['Dialog', 'Notify', 'Screen'],
        },

        // animations: 'all', // --- includes all animations
        // https://v2.quasar.dev/options/animations
        animations: [],

        // https://v2.quasar.dev/quasar-cli-vite/quasar-config-js#sourcefiles
        sourceFiles: {
            rootComponent: 'src/app.vue',
            //   router: 'src/router/index',
            //   store: 'src/store/index',
            //   registerServiceWorker: 'src-pwa/register-service-worker',
            //   serviceWorker: 'src-pwa/custom-service-worker',
            //   pwaManifestFile: 'src-pwa/manifest.json',
            //   electronMain: 'src-electron/electron-main',
            //   electronPreload: 'src-electron/electron-preload'
        },

        // https://v2.quasar.dev/quasar-cli-vite/developing-ssr/configuring-ssr
        ssr: {
            // ssrPwaHtmlFilename: 'offline.html', // do NOT use index.html as name!
            // will mess up SSR

            // extendSSRWebserverConf (esbuildConf) {},
            // extendPackageJson (json) {},

            pwa: false,

            // manualStoreHydration: true,
            // manualPostHydrationTrigger: true,

            prodPort: 3000, // The default port that the production server should use
            // (gets superseded if process.env.PORT is specified at runtime)

            middlewares: [
                'render', // keep this as last one
            ],
        },

        // https://v2.quasar.dev/quasar-cli-vite/developing-pwa/configuring-pwa
        pwa: {
            workboxMode: 'GenerateSW', // or 'injectManifest'
            injectPwaMetaTags: true,
            swFilename: 'sw.js',
            manifestFilename: 'manifest.json',
            useCredentialsForManifestTag: false,
            // useFilenameHashes: true,
            // extendGenerateSWOptions (cfg) {}
            // extendInjectManifestOptions (cfg) {},
            // extendManifestJson (json) {}
            // extendPWACustomSWConf (esbuildConf) {}
        },

        // Full list of options: https://v2.quasar.dev/quasar-cli-vite/developing-cordova-apps/configuring-cordova
        cordova: {
            // noIosLegacyBuildFlag: true, // uncomment only if you know what you are doing
        },

        // Full list of options: https://v2.quasar.dev/quasar-cli-vite/developing-capacitor-apps/configuring-capacitor
        capacitor: {
            hideSplashscreen: true,
        },

        // Full list of options: https://v2.quasar.dev/quasar-cli-vite/developing-electron-apps/configuring-electron
        electron: {
            // extendElectronMainConf (esbuildConf)
            // extendElectronPreloadConf (esbuildConf)

            inspectPort: 5858,

            bundler: 'packager', // 'packager' or 'builder'

            packager: {
                // https://github.com/electron-userland/electron-packager/blob/master/docs/api.md#options
                // OS X / Mac App Store
                // appBundleId: '',
                // appCategoryType: '',
                // osxSign: '',
                // protocol: 'myapp://path',
                // Windows only
                // win32metadata: { ... }
            },

            builder: {
                // https://www.electron.build/configuration/configuration

                appId: 'frontend',
            },
        },
    };
});

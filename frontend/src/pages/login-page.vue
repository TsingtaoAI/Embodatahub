<template>
    <div class="flex flex-center bg-grey-2" style="height: calc(100vh - 50px)">
        <div
            style="
                border-radius: 0;
                display: grid;
                grid-template-columns: 48px 460px 48px;
                grid-template-rows: 48px auto 48px;
            "
        >
            <div
                style="
                    border-bottom: 1px solid #e0e0e0;
                    border-right: 1px solid #e0e0e0;
                "
            />
            <div style="border-bottom: 1px solid #e0e0e0" />
            <div
                style="
                    border-bottom: 1px solid #e0e0e0;
                    border-left: 1px solid #e0e0e0;
                "
            />

            <div style="border-right: 1px solid #e0e0e0" />
            <div
                style="
                    background: white;
                    display: flex;
                    padding: 48px;
                    justify-content: center;
                    align-items: center;
                    text-align: center;
                "
            >
                <div style="width: 100%">
                    <img
                        src="/logo-vertical.png"
                        style="height: 64px; margin-bottom: 24px"
                    />

                    <h1
                        style="
                            font-size: 28px;
                            font-weight: 400;
                            margin-bottom: 24px;
                            margin-top: 0;
                            line-height: 36px;
                        "
                    >
                        {{ $t('auth.loginTitle') }}
                    </h1>

                    <!-- Loading state -->
                    <div
                        v-if="isLoadingProviders"
                        class="q-mb-md"
                        style="display: flex; justify-content: center"
                    >
                        <q-spinner color="primary" size="48px" />
                    </div>

                    <!-- Backend unavailable warning -->
                    <div
                        v-else-if="isProvidersError || noProvidersAvailable"
                        class="q-mb-md q-pa-md"
                        style="
                            background-color: #fff3cd;
                            border: 1px solid #ffc107;
                            border-radius: 4px;
                            color: #856404;
                        "
                    >
                        <div style="font-weight: 500; margin-bottom: 8px">
                            {{ $t('auth.backendDown') }}
                        </div>
                        <div style="font-size: 14px">
                            {{ $t('auth.backendUnavailable') }}
                        </div>
                        <q-btn
                            :label="$t('auth.reconnect')"
                            color="warning"
                            flat
                            class="q-mt-sm full-width"
                            @click="handleRefetchProviders"
                        />
                    </div>

                    <!-- Normal login/register UI -->
                    <template v-else>
                        <!-- Tab toggle: Login / Register -->
                        <div class="q-mb-lg">
                            <q-btn
                                flat
                                :color="mode === 'login' ? 'primary' : 'grey-7'"
                                :class="{ 'text-weight-bold': mode === 'login' }"
                                :label="$t('auth.login')"
                                @click="mode = 'login'"
                                no-caps
                            />
                            <q-btn
                                flat
                                :color="mode === 'register' ? 'primary' : 'grey-7'"
                                :class="{ 'text-weight-bold': mode === 'register' }"
                                :label="$t('auth.register')"
                                @click="mode = 'register'"
                                no-caps
                            />
                        </div>

                        <!-- Channel toggle: only when a code channel is switched on -->
                        <div v-if="availableChannels.length > 1" class="q-mb-md">
                            <q-btn
                                v-for="option in availableChannels"
                                :key="option"
                                flat
                                no-caps
                                size="sm"
                                :color="channel === option ? 'primary' : 'grey-7'"
                                :class="{ 'text-weight-bold': channel === option }"
                                :label="channelLabel(option)"
                                @click="selectChannel(option)"
                            />
                        </div>

                        <!-- Email / Password Form -->
                        <q-form
                            v-if="channel === 'password'"
                            @submit="onSubmit"
                            class="q-gutter-md"
                        >
                            <!-- Registration-only: Name -->
                            <q-input
                                v-if="mode === 'register'"
                                v-model="name"
                                :label="$t('auth.name')"
                                :rules="[
                                    (val: string) => !!val || $t('auth.nameRequired'),
                                ]"
                                outlined
                                dense
                                :disable="isSubmitting"
                            />

                            <!-- Email -->
                            <q-input
                                v-model="email"
                                :label="$t('auth.email')"
                                type="email"
                                :rules="[
                                    (val: string) => !!val || $t('auth.emailRequired'),
                                    (val: string) => /.+@.+/.test(val) || $t('auth.emailInvalid'),
                                ]"
                                outlined
                                dense
                                :disable="isSubmitting"
                            />

                            <!-- Registration-only: Phone (optional) -->
                            <q-input
                                v-if="mode === 'register'"
                                v-model="registerPhone"
                                :label="$t('auth.phoneOptional')"
                                type="tel"
                                :rules="[
                                    (val: string) => optionalPhoneRule(val),
                                ]"
                                outlined
                                dense
                                :disable="isSubmitting"
                            />

                            <!-- Password -->
                            <q-input
                                v-model="password"
                                :label="$t('auth.password')"
                                type="password"
                                :rules="[
                                    (val: string) => !!val || $t('auth.passwordRequired'),
                                    (val: string) => val.length >= 8 || $t('auth.passwordTooShort'),
                                ]"
                                outlined
                                dense
                                :disable="isSubmitting"
                            />

                            <!-- Registration-only: Confirm Password -->
                            <q-input
                                v-if="mode === 'register'"
                                v-model="confirmPassword"
                                :label="$t('auth.confirmPassword')"
                                type="password"
                                :rules="[
                                    (val: string) => !!val || $t('auth.confirmPasswordRequired'),
                                    (val: string) => val === password || $t('auth.passwordMismatch'),
                                ]"
                                outlined
                                dense
                                :disable="isSubmitting"
                            />

                            <!-- Submit button -->
                            <q-btn
                                type="submit"
                                :label="mode === 'login' ? $t('auth.login') : $t('auth.register')"
                                color="primary"
                                class="full-width"
                                :loading="isSubmitting"
                                no-caps
                            />
                        </q-form>

                        <!-- Verification-code Form (SMS / email) -->
                        <q-form v-else @submit="onSubmitCode" class="q-gutter-md">
                            <!-- 注册页会把没启用的验证码通道也列出来, 为的是让位置先可见。
                                 通道没启用时整个表单置灰, 这里说清楚为什么、去哪儿开。 -->
                            <div
                                v-if="!channelReady"
                                class="q-pa-sm"
                                style="
                                    background-color: #f5f5f5;
                                    border: 1px solid #e0e0e0;
                                    border-radius: 4px;
                                    color: #616161;
                                    font-size: 13px;
                                    text-align: left;
                                "
                            >
                                <div style="font-weight: 500">
                                    {{ $t('auth.channelNotEnabled') }}
                                </div>
                                <div class="q-mt-xs">
                                    {{ $t('auth.channelNotEnabledHint') }}
                                </div>
                            </div>

                            <q-input
                                v-if="mode === 'register'"
                                v-model="name"
                                :label="$t('auth.name')"
                                :rules="[
                                    (val: string) => !!val || $t('auth.nameRequired'),
                                ]"
                                outlined
                                dense
                                :disable="isSubmitting || !channelReady"
                            />

                            <!-- SMS: the phone number is the target -->
                            <q-input
                                v-if="channel === 'sms'"
                                v-model="phone"
                                :label="$t('auth.phone')"
                                type="tel"
                                :rules="[(val: string) => codeTargetRule(val)]"
                                outlined
                                dense
                                :disable="isSubmitting || !channelReady"
                            />
                            <!-- Email code: the email is the target -->
                            <q-input
                                v-else
                                v-model="email"
                                :label="$t('auth.email')"
                                type="email"
                                :rules="[(val: string) => codeTargetRule(val)]"
                                outlined
                                dense
                                :disable="isSubmitting || !channelReady"
                            />

                            <!-- SMS signup only: an optional email, for contact -->
                            <q-input
                                v-if="mode === 'register' && channel === 'sms'"
                                v-model="optionalEmail"
                                :label="$t('auth.emailOptional')"
                                type="email"
                                :rules="[
                                    (val: string) => !val || emailFormatRule(val),
                                ]"
                                outlined
                                dense
                                :disable="isSubmitting || !channelReady"
                            />

                            <div class="row no-wrap q-gutter-sm">
                                <q-input
                                    v-model="code"
                                    class="col"
                                    :label="$t('auth.code')"
                                    inputmode="numeric"
                                    :rules="[
                                        (val: string) => !!val || $t('auth.codeRequired'),
                                        (val: string) => /^\d{6}$/.test(val) || $t('auth.codeInvalid'),
                                    ]"
                                    outlined
                                    dense
                                    :disable="isSubmitting || !channelReady"
                                />
                                <q-btn
                                    :label="sendCodeLabel"
                                    color="primary"
                                    outline
                                    no-caps
                                    class="q-mt-xs"
                                    :disable="!canSendCode || isSubmitting"
                                    :loading="isSendingCode"
                                    @click="onSendCode"
                                />
                            </div>

                            <!-- Registration-only, optional: a password to go with it -->
                            <q-input
                                v-if="mode === 'register'"
                                v-model="password"
                                :label="$t('auth.passwordOptional')"
                                type="password"
                                :rules="[
                                    (val: string) => !val || val.length >= 8 || $t('auth.passwordTooShort'),
                                ]"
                                outlined
                                dense
                                :disable="isSubmitting || !channelReady"
                            />

                            <q-btn
                                type="submit"
                                :label="mode === 'login' ? $t('auth.login') : $t('auth.register')"
                                color="primary"
                                class="full-width"
                                :loading="isSubmitting"
                                :disable="!channelReady"
                                no-caps
                            />
                        </q-form>

                        <!-- Divider -->
                        <div
                            class="q-mt-lg q-mb-md text-grey-6"
                            style="font-size: 14px; display: flex; align-items: center"
                        >
                            <q-separator style="flex: 1" />
                            <span class="q-mx-sm">{{ $t('auth.orUseThirdParty') }}</span>
                            <q-separator style="flex: 1" />
                        </div>

                        <!-- OAuth buttons -->
                        <template v-if="availableProviders">
                            <q-btn
                                v-if="availableProviders.fakeOauth"
                                class="button-border full-width"
                                flat
                                outline
                                size="md"
                                :label="$t('auth.devLogin')"
                                @click="loginWithFakeOAuth"
                            />
                           <q-btn
                                v-if="availableProviders.google"
                                class="button-border full-width q-mt-md"
                                flat
                                outline
                                size="md"
                                :label="$t('auth.loginWithGoogle')"
                                @click="loginWithGoogle"
                            />
                            <q-btn
                                v-if="availableProviders.github"
                                class="button-border full-width q-mt-md"
                                flat
                                outline
                                size="md"
                                :label="$t('auth.loginWithGithub')"
                                @click="loginWithGitHub"
                            />
                        </template>
                    </template>

                    <div v-if="$route.query.error_msg" class="q-mt-lg">
                        <span class="text-negative">
                            {{ $route.query.error_msg }}
                        </span>
                    </div>
                </div>
            </div>
            <div style="border-left: 1px solid #e0e0e0" />

            <div
                style="
                    border-top: 1px solid #e0e0e0;
                    border-right: 1px solid #e0e0e0;
                "
            />
            <div style="border-top: 1px solid #e0e0e0" />
            <div
                style="
                    border-top: 1px solid #e0e0e0;
                    border-left: 1px solid #e0e0e0;
                "
            />
        </div>
    </div>
</template>

<script setup lang="ts">
import { useI18n } from 'vue-i18n';
import { useMutation, useQuery } from '@tanstack/vue-query';
import {
    getAvailableProviders,
    login,
    loginWithEmail,
    loginWithCode,
    registerWithEmail,
    registerWithCode,
    sendCode,
} from 'src/services/auth';
import { getMe } from 'src/services/queries/user';
import { computed, onUnmounted, ref, watch } from 'vue';
import { useRouter } from 'vue-router';
import { useQuasar } from 'quasar';

const { t } = useI18n();

const $router = useRouter();
const $q = useQuasar();

/**
 * `password` 是老路(邮箱+密码), 另外两条走验证码。默认必须落在 `password` 上:
 * 开关关着的时候页面要和加验证码之前**逐像素一致**。
 */
type LoginChannel = 'password' | 'sms' | 'emailCode';

const mode = ref<'login' | 'register'>('login');
const channel = ref<LoginChannel>('password');
const email = ref('');
const name = ref('');
const password = ref('');
const confirmPassword = ref('');
const phone = ref('');
const code = ref('');
const optionalEmail = ref('');
// 与 `phone` 分开: 那个是短信通道的「验证码目标」, 这个是注册时留的联系方式。
// 共用的话, 「为了收码而输的号」会在切回密码表单后静默变成资料手机号。
const registerPhone = ref('');
const isSubmitting = ref(false);
const isSendingCode = ref(false);
const countdown = ref(0);
let countdownTimer: ReturnType<typeof setInterval> | null = null;

const {
    data: availableProviders,
    isLoading: isLoadingProviders,
    isError: isProvidersError,
    refetch: refetchProviders,
} = useQuery({
    queryKey: ['available-providers'],
    queryFn: getAvailableProviders,
    staleTime: Infinity,
    retry: false,
    refetchInterval: (query) => (query.state.error ? 5000 : false),
});

const { data: me, error } = useQuery({
    queryKey: ['me'],
    queryFn: getMe,
    staleTime: 100,
    refetchInterval: 5000,
});

const noProvidersAvailable = computed(() => {
    if (!availableProviders.value) return false;
    // 这里问的是「还有没有任何一条能进门的路径」。以前只看三个 OAuth, 于是
    // 「只开验证码通道」时整个表单会被当成后端不可用而藏掉 —— 连带把可用的通道也埋了。
    return (
        !availableProviders.value.local &&
        !availableProviders.value.google &&
        !availableProviders.value.github &&
        !availableProviders.value.fakeOauth &&
        !availableProviders.value.sms &&
        !availableProviders.value.emailCode
    );
});

/** 只有一条通道时不必显示切换器 —— 那样开关关着时的 DOM 和加验证码之前完全一样。 */
const availableChannels = computed<LoginChannel[]>(() => {
    const list: LoginChannel[] = ['password'];
    // 邮箱验证码通道已移除：只保留「密码」和「手机号短信验证码」两条路径，
    // 登录页与注册页都不再展示邮箱验证码。
    if (availableProviders.value?.sms || mode.value === 'register') list.push('sms');
    return list;
});

/**
 * 当前通道是不是**真能用**(凭证齐、开关开着 ⇒ available-providers 报 true)。
 * 注册页会把没启用的通道也列出来, 所以表单还得单独问这一句。
 */
const channelReady = computed<boolean>(() => {
    if (channel.value === 'sms') return !!availableProviders.value?.sms;
    if (channel.value === 'emailCode')
        return !!availableProviders.value?.emailCode;
    return true;
});

const channelLabel = (value: LoginChannel): string => {
    if (value === 'sms') return t('auth.methodSms');
    if (value === 'emailCode') return t('auth.methodEmailCode');
    return t('auth.methodPassword');
};

const selectChannel = (value: LoginChannel): void => {
    channel.value = value;
    // 换通道就作废已输入的码; 倒计时不动 —— 冷却期在后端是按目标计的, 与通道无关。
    code.value = '';
};

// 通道被关掉(或前端拿到的是旧配置)时退回密码登录, 免得停在一个已隐藏的表单上。
watch(availableChannels, (channels) => {
    if (!channels.includes(channel.value)) {
        channel.value = 'password';
    }
});

const emailFormatRule = (val: string): boolean | string =>
    /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(val) || t('auth.emailInvalid');

/** 前端能认的大陆手机号写法(与后端 normalizePhone 收的口径一致)。 */
const CN_MOBILE_INPUT = /^(?:\+?86)?1[3-9]\d{9}$/;

/** 注册表单里那个**选填**手机号: 留空放行, 填了就必须是大陆手机号。 */
const optionalPhoneRule = (val: string): boolean | string =>
    !val ||
    CN_MOBILE_INPUT.test(val.replace(/[\s\-()]/g, '')) ||
    t('auth.phoneInvalid');

/** 验证码表单里那个「目标」字段的校验(手机号或邮箱, 取决于通道)。 */
const codeTargetRule = (val: string): boolean | string => {
    if (!val) {
        return channel.value === 'sms'
            ? t('auth.phoneRequired')
            : t('auth.emailRequired');
    }
    if (channel.value === 'sms') {
        return (
            CN_MOBILE_INPUT.test(val.replace(/[\s\-()]/g, '')) ||
            t('auth.phoneInvalid')
        );
    }
    return emailFormatRule(val);
};

const currentTarget = computed(() =>
    channel.value === 'sms' ? phone.value : email.value,
);

const isTargetValid = computed(
    () => codeTargetRule(currentTarget.value) === true,
);

const canSendCode = computed(
    () =>
        channelReady.value &&
        countdown.value === 0 &&
        !isSendingCode.value &&
        isTargetValid.value,
);

const sendCodeLabel = computed(() =>
    countdown.value > 0
        ? t('auth.resendIn', { seconds: countdown.value })
        : t('auth.sendCode'),
);

const startCountdown = (seconds: number): void => {
    countdown.value = seconds;
    if (countdownTimer !== null) clearInterval(countdownTimer);
    countdownTimer = setInterval(() => {
        countdown.value -= 1;
        if (countdown.value <= 0 && countdownTimer !== null) {
            clearInterval(countdownTimer);
            countdownTimer = null;
        }
    }, 1000);
};

onUnmounted(() => {
    if (countdownTimer !== null) clearInterval(countdownTimer);
});

const notifyError = (err: unknown, fallbackKey: string): void => {
    const axiosError = err as { response?: { data?: { message?: string } } };
    $q.notify({
        message: axiosError?.response?.data?.message || t(fallbackKey),
        color: 'negative',
        position: 'top',
    });
};

const onSendCode = async (): Promise<void> => {
    if (!canSendCode.value) return;
    isSendingCode.value = true;
    try {
        const result = await sendCode(
            channel.value === 'sms' ? 'sms' : 'email',
            currentTarget.value,
            mode.value === 'register' ? 'register' : 'login',
        );
        startCountdown(result.cooldownSeconds || 60);
        $q.notify({
            message: t('auth.codeSent'),
            color: 'positive',
            position: 'top',
        });
    } catch (err: unknown) {
        notifyError(err, 'auth.sendCodeFailed');
    } finally {
        isSendingCode.value = false;
    }
};

const loginWithGoogle = (): void => {
    login('google');
};
const loginWithGitHub = (): void => {
    login('github');
};
const loginWithFakeOAuth = (): void => {
    login('fake-oauth');
};

const onSubmit = async () => {
    isSubmitting.value = true;
    try {
        if (mode.value === 'login') {
            await loginWithEmail(email.value, password.value);
        } else {
            await registerWithEmail(
                name.value,
                email.value,
                password.value,
                registerPhone.value,
            );
        }
        $q.notify({
            message: mode.value === 'login' ? t('auth.loginSuccess') : t('auth.registerSuccess'),
            color: 'positive',
            position: 'top',
        });
        // Reload to clear auth cache and trigger route guard redirect
        globalThis.location.reload();
    } catch (err: unknown) {
        notifyError(err, 'auth.operationFailed');
    } finally {
        isSubmitting.value = false;
    }
};

const onSubmitCode = async (): Promise<void> => {
    // 注册页会把没启用的通道也列出来 ⇒ 表单是置灰的, 但按钮之外还得挡一道。
    if (!channelReady.value) return;
    isSubmitting.value = true;
    try {
        const target = currentTarget.value;
        const codeChannel = channel.value === 'sms' ? 'sms' : 'email';
        if (mode.value === 'login') {
            await loginWithCode(codeChannel, target, code.value);
        } else {
            await registerWithCode({
                name: name.value,
                channel: codeChannel,
                target,
                code: code.value,
                // 选填项留空就不发, 免得后端收到空串(IsOptional 只放过 undefined)。
                password: password.value || undefined,
                email:
                    channel.value === 'sms'
                        ? optionalEmail.value || undefined
                        : undefined,
            });
        }
        $q.notify({
            message:
                mode.value === 'login'
                    ? t('auth.loginSuccess')
                    : t('auth.registerSuccess'),
            color: 'positive',
            position: 'top',
        });
        // Reload to clear auth cache and trigger route guard redirect
        globalThis.location.reload();
    } catch (err: unknown) {
        notifyError(err, 'auth.operationFailed');
    } finally {
        isSubmitting.value = false;
    }
};

watch(
    [me, error],
    async ([_me, _error]) => {
        if (!!_me?.uuid && !_error) {
            await $router.push('/');
        }
    },
    { immediate: true },
);

const handleRefetchProviders = () => {
    void refetchProviders();
};
</script>

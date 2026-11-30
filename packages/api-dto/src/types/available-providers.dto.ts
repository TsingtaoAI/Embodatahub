export interface AvailableProvidersDto {
    google: boolean;
    github: boolean;
    fakeOauth: boolean;
    local: boolean;
    /**
     * 验证码通道。口径是「开关开了**且**凭证齐了」, 不是单看开关 ——
     * 否则前端会渲染出一个点了必然失败的死表单(见后端 services/verification/config.ts)。
     */
    sms: boolean;
    emailCode: boolean;
}

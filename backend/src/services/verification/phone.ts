/**
 * 手机号归一化: 存进库的永远是 E.164(+86 开头)。
 *
 * 不归一化的话, 同一个号会因为写法不同被当成两个账号 —— 「13812345678」和
 * 「+8613812345678」在库里是两个 user, 而唯一的手机号约束拦不住。
 *
 * 只收中国大陆手机号(1[3-9] 开头 11 位); 不匹配一律拒绝, 不做「尽力猜测」。
 */

const CN_MOBILE = /^\+861[3-9]\d{9}$/;

export function normalizePhone(raw: string): string | null {
    const compact = (raw ?? '').trim().replaceAll(/[\s\-()]/g, '');
    if (!compact) {
        return null;
    }

    let value: string;
    if (compact.startsWith('+86')) {
        value = `+86${compact.slice(3)}`;
    } else if (compact.startsWith('0086')) {
        value = `+86${compact.slice(4)}`;
    } else if (compact.startsWith('86') && compact.length === 13) {
        value = `+86${compact.slice(2)}`;
    } else if (compact.startsWith('1') && compact.length === 11) {
        value = `+86${compact}`;
    } else {
        return null;
    }

    return CN_MOBILE.test(value) ? value : null;
}

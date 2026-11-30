// \p{L}\p{N} 而不是 \w —— 名字允许任何语言的字母与数字(中文/日文/西里尔…),
// 但仍然禁掉空格与标点。原来只认 ASCII, 建项目/建任务时中文名一律被拒。
export const MISSION_NAME_REGEX = /^[\p{L}\p{N}_-]{3,50}$/u;

export const PROJECT_NAME_REGEX = /^[\p{L}\p{N}_-]{3,50}$/u;

export const NON_UUID_REGEX =
    /^(?![0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$)/;

import type { MessagePair } from './messages';

type Tree = { [key: string]: string | Tree };

/**
 * 把扁平的 `'a.b': ['中', 'En']` 展开成 vue-i18n 要的嵌套结构。
 * `index` 0 取中文，1 取英文。
 */
export function expand(
    messages: Record<string, MessagePair>,
    index: 0 | 1,
): Tree {
    const root: Tree = {};

    for (const [key, pair] of Object.entries(messages)) {
        const parts = key.split('.');
        const leaf = parts.pop();

        if (leaf === undefined) {
            continue;
        }

        let node = root;
        for (const part of parts) {
            if (typeof node[part] !== 'object') {
                node[part] = {};
            }
            node = node[part] as Tree;
        }

        node[leaf] = pair[index];
    }

    return root;
}

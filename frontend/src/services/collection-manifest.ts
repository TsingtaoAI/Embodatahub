import type { CollectionFile } from './collection-task-service';

export function buildCollectionManifest(selected: File[]): CollectionFile[] {
    const entries = selected.map((file) => {
        const webkitPath = (file as File & { webkitRelativePath?: string })
            .webkitRelativePath;
        const rawPath = webkitPath || file.name;
        const normalized = rawPath.replaceAll('\\', '/');
        const segments = normalized.split('/');
        const relativePath = (webkitPath ? segments.slice(1) : segments).join(
            '/',
        );
        if (
            !relativePath ||
            relativePath.startsWith('/') ||
            relativePath
                .split('/')
                .some(
                    (segment) =>
                        !segment || segment === '.' || segment === '..',
                ) ||
            /^[a-zA-Z]:/.test(relativePath)
        ) {
            throw new Error(`文件路径不安全：${rawPath}`);
        }
        return { relativePath, size: file.size, file };
    });

    const seen = new Set<string>();
    for (const entry of entries) {
        if (seen.has(entry.relativePath)) {
            throw new Error(`文件清单中有重复路径：${entry.relativePath}`);
        }
        seen.add(entry.relativePath);
    }

    return entries.sort((left, right) =>
        left.relativePath.localeCompare(right.relativePath),
    );
}

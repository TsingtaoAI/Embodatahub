import { describe, expect, it } from 'vitest';
import { buildCollectionManifest } from './collection-manifest';

function browserFile(name: string, relativePath: string, size: number): File {
    const file = new File(['x'.repeat(size)], name);
    Object.defineProperty(file, 'webkitRelativePath', { value: relativePath });
    return file;
}

describe('buildCollectionManifest', () => {
    it('removes the selected folder name and sorts files by normalized relative path', () => {
        const result = buildCollectionManifest([
            browserFile('b.bag', 'drive/z/b.bag', 8),
            browserFile('a.yml', 'drive/meta/a.yml', 4),
        ]);

        expect(
            result.map(({ relativePath, size }) => ({ relativePath, size })),
        ).toEqual([
            { relativePath: 'meta/a.yml', size: 4 },
            { relativePath: 'z/b.bag', size: 8 },
        ]);
    });

    it('rejects unsafe paths before task initialization', () => {
        expect(() =>
            buildCollectionManifest([
                browserFile('bad.bag', 'drive/../bad.bag', 1),
            ]),
        ).toThrow('文件路径不安全');
    });

    it('rejects duplicate normalized paths', () => {
        expect(() =>
            buildCollectionManifest([
                browserFile('same.bag', 'one/same.bag', 1),
                browserFile('same.bag', 'two/same.bag', 2),
            ]),
        ).toThrow('文件清单中有重复路径');
    });
});

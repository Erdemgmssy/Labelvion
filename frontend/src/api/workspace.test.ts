import { afterEach, describe, expect, it, vi } from 'vitest';
import { assetMedia, assetQuery, navigationPath, read, textNavigationPath, textQuery, write } from './workspace';
import { galleryRoute, parseProjectRoute, readGalleryContext, textRoute } from '../features/editor/navigation';
import { errorMessage, messages } from '../locales/messages';

afterEach(() => vi.unstubAllGlobals());

describe('workspace API', () => {
  it('sends the required client header and JSON on writes', async () => {
    const fetchStub = vi.fn().mockResolvedValue(Response.json({ id: 'project1' }, { status: 201 }));
    vi.stubGlobal('fetch', fetchStub);
    await expect(write('/api/v1/projects', 'POST', 'Yerel')).resolves.toEqual({ id: 'project1' });
    const [url, request] = fetchStub.mock.calls[0];
    expect(url).toBe('/api/v1/projects');
    expect(request.method).toBe('POST');
    expect(request.headers.get('x-labelvion-client')).toBe('web');
    expect(JSON.parse(request.body)).toEqual({ name: 'Yerel' });
  });

  it('translates API errors in both languages without using server messages', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({ code: 'duplicate_label', detail: 'ignored' }, { status: 409 })));
    await expect(read('/api/v1/projects')).rejects.toMatchObject({ code: 'duplicate_label' });
    expect(errorMessage(messages.tr, 'duplicate_label')).toContain('aynı adda');
    expect(errorMessage(messages.en, 'duplicate_label')).toContain('already exists');
    expect(errorMessage(messages.en, 'constructor')).toBe(messages.en.errors.request_failed);
    expect(Object.keys(messages.tr.errors).sort()).toEqual(Object.keys(messages.en.errors).sort());
  });

  it('escapes identifiers and only includes selected filters', () => {
    expect(assetQuery('a/b', 3, 'pending', '')).toBe('/api/v1/projects/a%2Fb/assets?page=3&status=pending');
    expect(assetQuery('a/b', 1, 'labeled', 'train', 'lbl_1')).toBe('/api/v1/projects/a%2Fb/assets?page=1&status=labeled&split=train&label_id=lbl_1');
    expect(navigationPath('a/b', 'img1', '', 'val', 'lbl_1')).toBe('/api/v1/projects/a%2Fb/assets/img1/navigation?split=val&label_id=lbl_1');
    expect(assetMedia('a/b', 'a?b', true)).toBe('/api/v1/projects/a%2Fb/assets/a%3Fb/media?thumbnail=true');
    const route = galleryRoute('a'.repeat(32), { status: 'labeled', split: 'train', label: 'lbl_1', page: 2 });
    expect(route).toContain('label=lbl_1');
    expect(readGalleryContext(route.split('?')[1])).toEqual({ status: 'labeled', split: 'train', label: 'lbl_1', page: 2 });
    expect(textQuery('a/b', 2, 'pending', 'val', 'l2')).toBe('/api/v1/projects/a%2Fb/texts?page=2&status=pending&split=val&label_id=l2');
    expect(textNavigationPath('a/b', 't1', 'labeled', '', 'l2')).toBe('/api/v1/projects/a%2Fb/texts/t1/navigation?status=labeled&label_id=l2');
    const tRoute = textRoute('a'.repeat(32), { status: 'pending', split: 'train', label: 'l2', page: 1 }, 'c'.repeat(32));
    expect(parseProjectRoute(tRoute)).toEqual({
      projectId: 'a'.repeat(32),
      assetId: undefined,
      textId: 'c'.repeat(32),
      context: { status: 'pending', split: 'train', label: 'l2', page: 1 },
    });
  });

  it('preserves revision conflict status and passes an abort signal for a structured PUT', async () => {
    const fetchStub = vi.fn().mockResolvedValue(Response.json({ code: 'revision_conflict' }, { status: 409 }));
    vi.stubGlobal('fetch', fetchStub);
    const signal = new AbortController().signal;
    const payload = { base_revision: 2, annotations: [], status: 'negative', split: 'test' } as const;
    const url = '/api/v1/projects/example/assets/image/annotation-set';

    await expect(write(url, 'PUT', { ...payload, annotations: [] }, signal)).rejects.toMatchObject({ status: 409, code: 'revision_conflict' });
    expect(fetchStub.mock.calls[0][0]).toBe(url);
    const options = fetchStub.mock.calls[0][1];
    expect(options.signal).toBe(signal);
    expect(options.headers.get('x-labelvion-client')).toBe('web');
    expect(JSON.parse(options.body)).toEqual(payload);
  });
});

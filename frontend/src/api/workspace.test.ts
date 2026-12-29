import { afterEach, describe, expect, it, vi } from 'vitest';
import { assetMedia, assetQuery, read, write } from './workspace';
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
    expect(request.headers.get('x-openlabel-client')).toBe('web');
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
    expect(assetMedia('a/b', 'a?b', true)).toBe('/api/v1/projects/a%2Fb/assets/a%3Fb/media?thumbnail=true');
  });
});

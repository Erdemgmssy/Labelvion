import { afterEach, describe, expect, it, vi } from 'vitest';
import { requestArchive, write } from './workspace';
import { datasetMessages } from '../locales/dataset';

afterEach(() => vi.unstubAllGlobals());

describe('dataset requests and labels', () => {
  it('requests an archive from the previewed project using the selected format and write header', async () => {
    const mock = vi.fn().mockResolvedValue(new Response(new Uint8Array([0x50, 0x4b]), { headers: { 'Content-Type': 'application/zip' } }));
    vi.stubGlobal('fetch', mock);
    const token = 'e'.repeat(64);
    const signal = new AbortController().signal;
    const result = await requestArchive('p/id', 'coco', token, signal);
    expect(result.type).toBe('application/zip');
    const [url, request] = mock.mock.calls[0];
    expect(url).toBe('/api/v1/projects/p%2Fid/exports');
    expect(request.headers['X-OpenLabel-Client']).toBe('web');
    expect(request.signal).toBe(signal);
    expect(JSON.parse(request.body)).toEqual({ format: 'coco', token });
  });

  it('retains a stale preview error instead of downloading the error body', async () => {
    const mocked = vi.fn().mockImplementation(() => Promise.resolve(Response.json({ code: 'export_preview_changed' }, { status: 409 })));
    vi.stubGlobal('fetch', mocked);
    await expect(requestArchive('project', 'yolo', 'preview', new AbortController().signal)).rejects.toMatchObject({
      code: 'export_preview_changed', status: 409,
    });
  });

  it('sends settings unchanged and requires a split action value and confirmation token on apply', async () => {
    const mock = vi.fn().mockResolvedValue(Response.json({ changes: [] }));
    vi.stubGlobal('fetch', mock);
    const payload = { action: 'apply', train: 70, val: 20, test: 10, seed: 9, token: 'token' };
    await write('/api/v1/projects/project/splits', 'POST', payload);
    expect(JSON.parse(mock.mock.calls[0][1].body)).toEqual(payload);
    expect(mock.mock.calls[0][1].headers.get('X-OpenLabel-Client')).toBe('web');
  });

  it('provides matching finding keys in English and Turkish', () => {
    expect(Object.keys(datasetMessages.tr.issue).sort()).toEqual(Object.keys(datasetMessages.en.issue).sort());
  });
});

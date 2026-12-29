import { afterEach, describe, expect, it, vi } from 'vitest';
import { isServiceReady } from './health';

afterEach(() => vi.unstubAllGlobals());

describe('service readiness', () => {
  it('requests the same-origin health route', async () => {
    const signal = new AbortController().signal;
    const fetchStub = vi.fn().mockResolvedValue(Response.json({ status: 'ok', database: 'ok' }));
    vi.stubGlobal('fetch', fetchStub);

    await expect(isServiceReady(signal)).resolves.toBe(true);
    expect(fetchStub).toHaveBeenCalledWith('/api/v1/health', { signal, cache: 'no-store' });
  });

  it('reports an unavailable database as unavailable', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(null, { status: 503 })));
    await expect(isServiceReady(new AbortController().signal)).resolves.toBe(false);
  });
});

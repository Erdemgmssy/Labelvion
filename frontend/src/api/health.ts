export async function isServiceReady(signal: AbortSignal): Promise<boolean> {
  const response = await fetch('/api/v1/health', { signal, cache: 'no-store' });
  if (!response.ok) {
    return false;
  }
  const health = (await response.json()) as { status?: string; database?: string } | null;
  return health?.status === 'ok' && health.database === 'ok';
}

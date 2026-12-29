import { useEffect, useState } from 'react';
import { errorCode, read } from '../api/workspace';

type Result<T> = { data: T; error?: never } | { error: string; data?: never };

export function useQuery<T>(url: string) {
  const [revision, setRevision] = useState(0);
  const [result, setResult] = useState<{ url: string; revision: number; value: Result<T> }>();

  useEffect(() => {
    const request = new AbortController();
    read<T>(url, request.signal).then(
      (data) => { if (!request.signal.aborted) setResult({ url, revision, value: { data } }); },
      (error) => { if (!request.signal.aborted) setResult({ url, revision, value: { error: errorCode(error) } }); },
    );
    return () => request.abort();
  }, [url, revision]);

  const current = result?.url === url && result.revision === revision ? result.value : undefined;
  return { data: current?.data, error: current?.error, loading: !current, refresh: () => setRevision((n) => n + 1) };
}

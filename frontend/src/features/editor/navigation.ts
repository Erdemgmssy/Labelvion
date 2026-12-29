export interface GalleryContext { status: string; split: string; page: number }

export function readGalleryContext(query: string): GalleryContext {
  const params = new URLSearchParams(query);
  const status = params.get('status') ?? '';
  const split = params.get('split') ?? '';
  const requested = Number(params.get('page') ?? '1');
  return {
    status: ['pending', 'labeled', 'negative'].includes(status) ? status : '',
    split: ['unassigned', 'train', 'val', 'test'].includes(split) ? split : '',
    page: Number.isInteger(requested) && requested >= 1 && requested <= 1_000_000 ? requested : 1,
  };
}

export function parseProjectRoute(hash: string) {
  const [path, query = ''] = hash.split('?', 2);
  const match = /^#\/projects\/([a-f0-9]{32})(?:\/edit\/([a-f0-9]{32}))?$/.exec(path);
  return { projectId: match?.[1], assetId: match?.[2], context: readGalleryContext(query) };
}

export function galleryRoute(projectId: string, context: GalleryContext, assetId?: string): string {
  const params = new URLSearchParams();
  if (context.status) params.set('status', context.status);
  if (context.split) params.set('split', context.split);
  if (context.page > 1) params.set('page', String(context.page));
  return `#/projects/${encodeURIComponent(projectId)}${assetId ? `/edit/${encodeURIComponent(assetId)}` : ''}${params.size ? `?${params}` : ''}`;
}

export interface GalleryContext { status: string; split: string; label?: string; page: number }

export function readGalleryContext(query: string): GalleryContext {
  const params = new URLSearchParams(query);
  const status = params.get('status') ?? '';
  const split = params.get('split') ?? '';
  const rawLabel = params.get('label') ?? '';
  const requested = Number(params.get('page') ?? '1');
  const label = /^[A-Za-z0-9_-]{1,64}$/.test(rawLabel) ? rawLabel : '';
  return {
    status: ['pending', 'labeled', 'negative'].includes(status) ? status : '',
    split: ['unassigned', 'train', 'val', 'test'].includes(split) ? split : '',
    ...(label ? { label } : {}),
    page: Number.isInteger(requested) && requested >= 1 && requested <= 1_000_000 ? requested : 1,
  };
}

export function parseProjectRoute(hash: string): {
  projectId: string | undefined;
  assetId: string | undefined;
  textId?: string;
  context: GalleryContext;
} {
  const [path, query = ''] = hash.split('?', 2);
  const imageMatch = /^#\/projects\/([a-f0-9]{32})(?:\/edit\/([a-f0-9]{32}))?$/.exec(path);
  if (imageMatch) {
    return { projectId: imageMatch[1], assetId: imageMatch[2], context: readGalleryContext(query) };
  }
  const textMatch = /^#\/projects\/([a-f0-9]{32})\/text\/([a-f0-9]{32})$/.exec(path);
  if (textMatch) {
    return { projectId: textMatch[1], assetId: undefined, textId: textMatch[2], context: readGalleryContext(query) };
  }
  return { projectId: undefined, assetId: undefined, context: readGalleryContext(query) };
}

export function galleryRoute(projectId: string, context: GalleryContext, assetId?: string): string {
  const params = new URLSearchParams();
  if (context.status) params.set('status', context.status);
  if (context.split) params.set('split', context.split);
  if (context.label) params.set('label', context.label);
  if (context.page > 1) params.set('page', String(context.page));
  return `#/projects/${encodeURIComponent(projectId)}${assetId ? `/edit/${encodeURIComponent(assetId)}` : ''}${params.size ? `?${params}` : ''}`;
}

export function textRoute(projectId: string, context: GalleryContext, textId: string): string {
  const params = new URLSearchParams();
  if (context.status) params.set('status', context.status);
  if (context.split) params.set('split', context.split);
  if (context.label) params.set('label', context.label);
  if (context.page > 1) params.set('page', String(context.page));
  return `#/projects/${encodeURIComponent(projectId)}/text/${encodeURIComponent(textId)}${params.size ? `?${params}` : ''}`;
}

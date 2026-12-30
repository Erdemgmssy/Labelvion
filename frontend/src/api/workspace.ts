export type TaskType = 'object_detection' | 'image_classification' | 'text_classification' | 'span_annotation';
export type ProjectTemplate = 'sentiment_analysis';

export function isTextTask(taskType: TaskType | string | undefined): boolean {
  return taskType === 'text_classification' || taskType === 'span_annotation';
}

export interface Project {
  id: string;
  name: string;
  task_type: TaskType;
  template?: ProjectTemplate | null;
  created_at: string;
  image_count: number;
  completed_count: number;
}

export interface Label {
  id: string;
  name: string;
  sort_order: number;
}

export type AssetStatus = 'pending' | 'labeled' | 'negative';
export type AssetSplit = 'unassigned' | 'train' | 'val' | 'test';

export interface Asset {
  id: string;
  original_name: string;
  width: number;
  height: number;
  status: AssetStatus;
  split: AssetSplit;
  revision: number;
}

export interface AssetPage {
  items: Asset[];
  page: number;
  page_size: number;
  total: number;
}

export type PolygonPoint = [number, number];

export interface Annotation {
  id: string;
  label_id: string;
  x: number;
  y: number;
  width: number;
  height: number;
  points?: PolygonPoint[];
}

export interface AnnotationContent {
  annotations: Annotation[];
  classification_label_id?: string | null;
  status: AssetStatus;
  split: AssetSplit;
}

export interface AnnotationSet extends AnnotationContent { base_revision: number }
export interface AssetDetail extends Asset, AnnotationContent {}

export interface AssetNavigation {
  items: Asset[];
  previous_id: string | null;
  next_id: string | null;
  position: number;
  total: number;
  outside_filter: boolean;
}

export interface UploadResult {
  name: string;
  asset_id: string | null;
  error: string | null;
}

export interface TextSpan {
  id: string;
  label_id: string;
  start: number;
  end: number;
}

export interface TextItemSummary {
  id: string;
  original_name: string;
  source_row?: number | null;
  preview: string;
  char_count: number;
  status: AssetStatus;
  split: AssetSplit;
  revision: number;
  classification_label_id?: string | null;
  span_count: number;
}

export interface TextItemPage {
  items: TextItemSummary[];
  page: number;
  page_size: number;
  total: number;
}

export interface TextAnnotationContent {
  classification_label_id?: string | null;
  spans: TextSpan[];
  status: AssetStatus;
  split: AssetSplit;
}

export interface TextAnnotationSet extends TextAnnotationContent { base_revision: number }

export interface TextItemDetail extends TextAnnotationContent {
  id: string;
  original_name: string;
  source_row?: number | null;
  content: string;
  char_count: number;
  revision: number;
}

export interface TextNavigation {
  items: TextItemSummary[];
  previous_id: string | null;
  next_id: string | null;
  position: number;
  total: number;
  outside_filter: boolean;
}

export class ApiError extends Error {
  constructor(readonly code: string, readonly status?: number) { super(code); }
}

function responseError(payload: unknown, status: number): ApiError {
  if (payload && typeof payload === 'object' && 'code' in payload && typeof payload.code === 'string') {
    return new ApiError(payload.code, status);
  }
  return new ApiError('request_failed', status);
}

export const projectsPath = '/api/v1/projects';
const clientHeader = 'X-Labelvion-Client';

export function projectPath(id: string): string {
  return `${projectsPath}/${encodeURIComponent(id)}`;
}

export async function read<T>(url: string, signal?: AbortSignal): Promise<T> {
  const response = await fetch(url, { signal, cache: 'no-store' });
  if (!response.ok) throw responseError(await response.json().catch(() => null), response.status);
  return response.json() as Promise<T>;
}

export async function write<T>(
  url: string, method: 'POST' | 'PATCH' | 'PUT' | 'DELETE', data?: string | object, signal?: AbortSignal,
): Promise<T> {
  const headers = new Headers({ [clientHeader]: 'web' });
  if (data !== undefined) headers.set('Content-Type', 'application/json');
  const response = await fetch(url, {
    method, headers, signal, body: data === undefined ? undefined : JSON.stringify(typeof data === 'string' ? { name: data } : data),
  });
  if (!response.ok) throw responseError(await response.json().catch(() => null), response.status);
  return response.status === 204 ? undefined as T : response.json() as Promise<T>;
}

export type ExportFormat = 'yolo' | 'coco' | 'yolo_seg' | 'coco_seg' | 'folder_cls' | 'csv_cls' | 'csv_text' | 'openlabel_json';

export async function requestArchive(projectId: string, format: ExportFormat, token: string, signal: AbortSignal): Promise<Blob> {
  const response = await fetch(`${projectPath(projectId)}/exports`, {
    method: 'POST', signal, headers: { [clientHeader]: 'web', 'Content-Type': 'application/json' },
    body: JSON.stringify({ format, token }),
  });
  if (!response.ok) throw responseError(await response.json().catch(() => null), response.status);
  return response.blob();
}

export async function downloadExport(projectId: string, format: ExportFormat, token: string, signal: AbortSignal): Promise<void> {
  const archive = await requestArchive(projectId, format, token, signal);
  if (signal.aborted) return;
  const url = URL.createObjectURL(archive);
  const link = document.createElement('a');
  link.href = url;
  link.download = `labelvion-${format}.zip`;
  document.body.append(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

export type ImportFormat = 'yolo' | 'coco';

export interface DatasetImportPreview {
  token: string;
  labels: string[];
  images: number;
  boxes: number;
  negative: number;
  splits: Partial<Record<AssetSplit, number>>;
}

export function importDataset(format: ImportFormat, name: string, archive: File): Promise<DatasetImportPreview>;
export function importDataset(format: ImportFormat, name: string, archive: File, token: string): Promise<Project>;
export async function importDataset(format: ImportFormat, name: string, archive: File, token?: string): Promise<DatasetImportPreview | Project> {
  const body = new FormData();
  body.set('name', name);
  body.set('archive', archive);
  if (token !== undefined) body.set('token', token);
  const response = await fetch(`/api/v1/dataset-imports/${format}${token === undefined ? '/preview' : ''}`, {
    method: 'POST', headers: { [clientHeader]: 'web' }, body,
  });
  if (!response.ok) throw responseError(await response.json().catch(() => null), response.status);
  return response.json() as Promise<DatasetImportPreview | Project>;
}

export function assetQuery(projectId: string, page: number, status: string, split: string, label = ''): string {
  const query = new URLSearchParams({ page: String(page) });
  if (status) query.set('status', status);
  if (split) query.set('split', split);
  if (label) query.set('label_id', label);
  return `${projectPath(projectId)}/assets?${query}`;
}

export function assetPath(projectId: string, assetId: string): string {
  return `${projectPath(projectId)}/assets/${encodeURIComponent(assetId)}`;
}

export function assetMedia(projectId: string, assetId: string, thumbnail = false): string {
  return `${assetPath(projectId, assetId)}/media${thumbnail ? '?thumbnail=true' : ''}`;
}

export function navigationPath(projectId: string, assetId: string, status: string, split: string, label = ''): string {
  const query = new URLSearchParams();
  if (status) query.set('status', status);
  if (split) query.set('split', split);
  if (label) query.set('label_id', label);
  return `${assetPath(projectId, assetId)}/navigation${query.size ? `?${query}` : ''}`;
}

export function textQuery(projectId: string, page: number, status: string, split: string, label = ''): string {
  const query = new URLSearchParams({ page: String(page) });
  if (status) query.set('status', status);
  if (split) query.set('split', split);
  if (label) query.set('label_id', label);
  return `${projectPath(projectId)}/texts?${query}`;
}

export function textPath(projectId: string, textId: string): string {
  return `${projectPath(projectId)}/texts/${encodeURIComponent(textId)}`;
}

export function textNavigationPath(projectId: string, textId: string, status: string, split: string, label = ''): string {
  const query = new URLSearchParams();
  if (status) query.set('status', status);
  if (split) query.set('split', split);
  if (label) query.set('label_id', label);
  return `${textPath(projectId, textId)}/navigation${query.size ? `?${query}` : ''}`;
}

export type TxtMode = 'document' | 'lines';

export interface TextFileOutcome {
  name: string;
  valid: number;
  imported: number;
  duplicates: number;
  skipped_empty: number;
  columns: string[];
  selected_column: string | null;
  samples: string[];
  error: string | null;
}

export interface TextImportPreview {
  total_valid: number;
  total_duplicates: number;
  total_empty: number;
  files: TextFileOutcome[];
}

export interface TextImportResult {
  total_imported: number;
  total_duplicates: number;
  total_empty: number;
  files: TextFileOutcome[];
}

export async function previewTextFiles(
  projectId: string, files: File[], txtMode: TxtMode, csvColumn: string, signal?: AbortSignal,
): Promise<TextImportPreview> {
  const body = new FormData();
  files.forEach((file) => body.append('files', file));
  body.set('txt_mode', txtMode);
  if (csvColumn) body.set('csv_column', csvColumn);
  const response = await fetch(`${projectPath(projectId)}/texts/preview`, {
    method: 'POST', signal, headers: { [clientHeader]: 'web' }, body,
  });
  if (!response.ok) throw responseError(await response.json().catch(() => null), response.status);
  return response.json() as Promise<TextImportPreview>;
}

export async function importTextFiles(
  projectId: string, files: File[], txtMode: TxtMode, csvColumn: string, signal?: AbortSignal,
): Promise<TextImportResult> {
  const body = new FormData();
  files.forEach((file) => body.append('files', file));
  body.set('txt_mode', txtMode);
  if (csvColumn) body.set('csv_column', csvColumn);
  const response = await fetch(`${projectPath(projectId)}/texts`, {
    method: 'POST', signal, headers: { [clientHeader]: 'web' }, body,
  });
  if (!response.ok) throw responseError(await response.json().catch(() => null), response.status);
  return response.json() as Promise<TextImportResult>;
}

export function uploadAssets(
  projectId: string, files: File[], onProgress: (value: number) => void, signal: AbortSignal,
): Promise<UploadResult[]> {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    const abort = () => request.abort();
    if (signal.aborted) { reject(new ApiError('upload_interrupted')); return; }
    request.open('POST', `${projectPath(projectId)}/assets`);
    request.setRequestHeader(clientHeader, 'web');
    request.responseType = 'json';
    request.upload.onprogress = (event) => {
      if (event.lengthComputable) onProgress(Math.round(event.loaded * 100 / event.total));
    };
    request.onload = () => {
      if (request.status >= 200 && request.status < 300 && Array.isArray(request.response)) {
        resolve(request.response as UploadResult[]);
      } else {
        reject(responseError(request.response, request.status));
      }
    };
    request.onerror = () => reject(new ApiError('request_failed'));
    request.onabort = () => reject(new ApiError('upload_interrupted'));
    request.onloadend = () => signal.removeEventListener('abort', abort);
    signal.addEventListener('abort', abort, { once: true });
    const form = new FormData();
    files.forEach((file) => form.append('files', file));
    request.send(form);
  });
}

export function errorCode(error: unknown): string {
  return error instanceof ApiError ? error.code : 'request_failed';
}

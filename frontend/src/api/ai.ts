import { ApiError, projectPath, read, write } from './workspace';

export type AiTaskType =
  | 'object_detection'
  | 'polygon_segmentation'
  | 'image_classification'
  | 'text_classification'
  | 'span_annotation'
  | 'sentiment_analysis';

export type DevicePreference = 'auto' | 'cpu' | 'directml' | 'cuda';

export interface HardwareStatus {
  ort_available: boolean;
  ort_version: string | null;
  tokenizers_available: boolean;
  tokenizers_version: string | null;
  available_providers: string[];
  gpu_providers: string[];
  preferred_device: DevicePreference;
  active_device: string;
  fallback_to_cpu: boolean;
  max_loaded_models: number;
  loaded_models: string[];
  memory_rss_mb: number | null;
  models_directory_name?: string;
}

export interface AdapterInfo {
  id: string;
  name: string;
  supported_tasks: AiTaskType[];
  requires_tokenizer: boolean;
  supports_prompts: boolean;
}

export interface ModelHardwareReq {
  min_ram_gb: number;
  min_vram_gb: number | null;
  disk_mb: number;
  supports_cpu: boolean;
  supports_gpu: boolean;
}

export interface AiModelEntry {
  id: string;
  source: 'catalog' | 'custom';
  name: string;
  version: string;
  catalog_version: string;
  description_en: string;
  description_tr: string;
  task_type: AiTaskType;
  supported_tasks: AiTaskType[];
  adapter: string;
  license: string;
  weight_license: string;
  commercial_use: boolean;
  model_source: string;
  upstream_repo: string | null;
  revision: string | null;
  languages: string[];
  classes: string[];
  fixed_classes: boolean;
  prompt_modes: ('point' | 'box')[];
  size_bytes: number;
  hardware: ModelHardwareReq;
  default_threshold: number;
  installed: boolean;
  enabled: boolean;
  is_default: boolean;
  loaded: boolean;
  installed_at: string | null;
  update_available: boolean;
  manifest: Record<string, unknown>;
}

export interface AiJob {
  id: string;
  kind: 'download' | 'inference';
  status: 'queued' | 'running' | 'completed' | 'failed' | 'cancelled';
  model_id: string | null;
  project_id: string | null;
  done: number;
  total: number;
  error_code: string | null;
  result: Record<string, unknown> | null;
  created_at: string;
  updated_at: string;
}

export interface AiSuggestion {
  id: string;
  project_id: string;
  target_type: 'asset' | 'text';
  target_id: string;
  target_revision: number;
  task_type: AiTaskType;
  model_id: string;
  model_version: string;
  suggested_label: string;
  mapped_label_id: string | null;
  confidence: number;
  payload: Record<string, unknown>;
  status: 'pending' | 'approved' | 'rejected';
  created_at: string;
}

export interface PredictResponse {
  suggestions: AiSuggestion[];
  latency_ms: number;
  provider: string;
  device: string;
  fallback_to_cpu: boolean;
  model_id: string;
  model_version: string;
}

export interface CustomModelValidation {
  valid: boolean;
  inputs: { role: string; name: string; shape: (number | string | null)[]; type: string }[];
  outputs: { role: string; name: string; shape: (number | string | null)[]; type: string }[];
  provider: string;
  latency_ms: number;
  sample_count: number;
}

export interface CustomModelImportResult {
  model: AiModelEntry;
  validation: CustomModelValidation;
}

const aiBase = '/api/v1/ai';

export function getAiHardware(signal?: AbortSignal): Promise<HardwareStatus> {
  return read<HardwareStatus>(`${aiBase}/hardware`, signal);
}

export function updateAiSettings(
  data: { preferred_device?: DevicePreference; max_loaded_models?: number },
): Promise<{ settings: Record<string, unknown>; hardware: HardwareStatus }> {
  return write(`${aiBase}/settings`, 'PUT', data);
}

export function unloadAiModels(modelId?: string): Promise<{ unloaded: number }> {
  return write(`${aiBase}/unload`, 'POST', modelId ? { model_id: modelId } : {});
}

export function listAiAdapters(signal?: AbortSignal): Promise<AdapterInfo[]> {
  return read<AdapterInfo[]>(`${aiBase}/adapters`, signal);
}

export function listAiModels(taskType?: AiTaskType, signal?: AbortSignal): Promise<AiModelEntry[]> {
  const query = taskType ? `?task_type=${encodeURIComponent(taskType)}` : '';
  return read<AiModelEntry[]>(`${aiBase}/models${query}`, signal);
}

export function downloadAiModel(modelId: string): Promise<AiJob> {
  return write<AiJob>(`${aiBase}/models/${encodeURIComponent(modelId)}/download`, 'POST', { confirmed: true });
}

export function enableAiModel(modelId: string): Promise<AiModelEntry> {
  return write<AiModelEntry>(`${aiBase}/models/${encodeURIComponent(modelId)}/enable`, 'POST');
}

export function disableAiModel(modelId: string): Promise<AiModelEntry> {
  return write<AiModelEntry>(`${aiBase}/models/${encodeURIComponent(modelId)}/disable`, 'POST');
}

export function setDefaultAiModel(modelId: string): Promise<AiModelEntry> {
  return write<AiModelEntry>(`${aiBase}/models/${encodeURIComponent(modelId)}/default`, 'POST');
}

export function deleteAiModel(modelId: string): Promise<{ deleted: string }> {
  return write<{ deleted: string }>(`${aiBase}/models/${encodeURIComponent(modelId)}`, 'DELETE');
}

export function getAiModelManifest(modelId: string): Promise<Record<string, unknown>> {
  return read<Record<string, unknown>>(`${aiBase}/models/${encodeURIComponent(modelId)}/manifest`);
}

export async function importCustomAiModel(params: {
  manifest: Record<string, unknown>;
  modelFile: File;
  tokenizerFile?: File | null;
  configFile?: File | null;
}): Promise<CustomModelImportResult> {
  const body = new FormData();
  body.set('manifest', JSON.stringify(params.manifest));
  body.set('model_file', params.modelFile);
  if (params.tokenizerFile) body.set('tokenizer_file', params.tokenizerFile);
  if (params.configFile) body.set('config_file', params.configFile);
  const response = await fetch(`${aiBase}/models/custom`, {
    method: 'POST',
    headers: { 'X-OpenLabel-Client': 'web' },
    body,
  });
  if (!response.ok) {
    const payload = await response.json().catch(() => null);
    const code = payload && typeof payload === 'object' && 'code' in payload && typeof payload.code === 'string'
      ? payload.code : 'request_failed';
    throw new ApiError(code, response.status);
  }
  return response.json() as Promise<CustomModelImportResult>;
}

export function getAiJob(jobId: string, signal?: AbortSignal): Promise<AiJob> {
  return read<AiJob>(`${aiBase}/jobs/${encodeURIComponent(jobId)}`, signal);
}

export function cancelAiJob(jobId: string): Promise<AiJob> {
  return write<AiJob>(`${aiBase}/jobs/${encodeURIComponent(jobId)}/cancel`, 'POST');
}

export function predictSingle(projectId: string, body: {
  target_type: 'asset' | 'text';
  target_id: string;
  model_id?: string;
  task_override?: AiTaskType;
  threshold?: number;
  class_map?: Record<string, string>;
  prompt?: { points?: number[][]; point_labels?: number[]; box?: number[] };
  replace_pending?: boolean;
}): Promise<PredictResponse> {
  return write<PredictResponse>(`${projectPath(projectId)}/ai/predict`, 'POST', body);
}

export function startBatchPredict(projectId: string, body: {
  target_ids?: string[];
  only_pending?: boolean;
  model_id?: string;
  task_override?: AiTaskType;
  threshold?: number;
  class_map?: Record<string, string>;
  replace_pending?: boolean;
}): Promise<AiJob> {
  return write<AiJob>(`${projectPath(projectId)}/ai/batch`, 'POST', body);
}

export function listSuggestions(
  projectId: string,
  params?: { target_type?: 'asset' | 'text'; target_id?: string; status?: 'pending' | 'approved' | 'rejected' | 'all'; min_confidence?: number },
  signal?: AbortSignal,
): Promise<AiSuggestion[]> {
  const search = new URLSearchParams();
  if (params?.target_type) search.set('target_type', params.target_type);
  if (params?.target_id) search.set('target_id', params.target_id);
  if (params?.status) search.set('status', params.status);
  if (params?.min_confidence !== undefined) search.set('min_confidence', String(params.min_confidence));
  const qs = search.toString() ? `?${search.toString()}` : '';
  return read<AiSuggestion[]>(`${projectPath(projectId)}/ai/suggestions${qs}`, signal);
}

export function updateSuggestion(
  projectId: string,
  suggestionId: string,
  body: { mapped_label_id?: string; payload?: Record<string, unknown> },
): Promise<AiSuggestion> {
  return write<AiSuggestion>(`${projectPath(projectId)}/ai/suggestions/${encodeURIComponent(suggestionId)}`, 'PATCH', body);
}

export function approveSuggestions(
  projectId: string,
  suggestionIds: string[],
  labelOverrideId?: string,
): Promise<{ approved: number; revision: number; saved: Record<string, unknown> }> {
  return write(`${projectPath(projectId)}/ai/suggestions/approve`, 'POST', {
    suggestion_ids: suggestionIds,
    ...(labelOverrideId ? { label_override_id: labelOverrideId } : {}),
  });
}

export function rejectSuggestions(
  projectId: string,
  suggestionIds: string[],
): Promise<{ rejected: number }> {
  return write(`${projectPath(projectId)}/ai/suggestions/reject`, 'POST', {
    suggestion_ids: suggestionIds,
  });
}

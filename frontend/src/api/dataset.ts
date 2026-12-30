import type { AssetSplit, ExportFormat, TaskType } from './workspace';

export type AssignedSplit = Exclude<AssetSplit, 'unassigned'>;
export type SplitCounts = Record<AssignedSplit, number>;

export interface DatasetStatistics {
  task_type?: TaskType;
  template?: string | null;
  total_images: number;
  total_items?: number;
  labeled: number;
  pending: number;
  negative: number;
  total_boxes: number;
  total_spans?: number;
  total_classifications?: number;
  class_count: number;
  completion: number;
  splits: Record<AssetSplit, number>;
  classes: { id: string; name: string; objects: number; images: number }[];
}

export interface SplitSettings {
  train: number;
  val: number;
  test: number;
  seed: number;
}

export interface SplitPlan {
  token: string;
  counts: SplitCounts;
  eligible: number;
  excluded: number;
  reassigned: number;
  changes: { id: string; name: string; previous: AssetSplit; next: AssignedSplit }[];
}

export type Severity = 'error' | 'warning' | 'info';

export interface Finding {
  code: string;
  severity: Severity;
  blocks_export: boolean;
  asset_id: string | null;
  name: string | null;
  count: number;
  related_asset_id?: string | null;
  related_name?: string | null;
  label_id?: string | null;
  label_name?: string | null;
  detail?: string | null;
}

export interface SimilarPair {
  asset_id: string;
  name: string;
  split: AssetSplit;
  related_asset_id: string;
  related_name: string;
  related_split: AssetSplit;
  distance: number;
  similarity: number;
  cross_split: boolean;
}

export interface QualitySummary {
  similar_pairs: number;
  cross_split_leaks: number;
  imbalanced_classes: number;
  inconsistent_annotations: number;
}

export interface DatasetQuality {
  ready: boolean;
  findings: Finding[];
  similar_pairs?: SimilarPair[];
  summary?: QualitySummary;
}

export interface ExportPreview extends DatasetQuality {
  task_type?: TaskType;
  formats?: ExportFormat[];
  token: string;
  images: number;
  boxes: number;
  spans?: number;
  classified?: number;
  classes: number;
  negative: number;
  splits: SplitCounts;
  excluded: { id: string; name: string; reasons: string[] }[];
}

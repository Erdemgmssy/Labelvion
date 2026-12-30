# Changelog

All notable changes to Labelvion are documented in this file.

## [1.0.0] (unreleased) — 2026-12-30

### Added
- **Vision Annotation (Stages 1–6):**
  - Object Detection bounding box editor (`B`, `V`, zoom/pan, 55-step Undo/Redo, revision-checked autosave with `409 Conflict` resolution, IndexedDB local draft recovery).
  - Polygon Segmentation (`P`, vertex drag, midpoint insertion, vertex removal) with YOLO Segmentation and COCO Segmentation ZIP export.
  - Image Classification (`1`–`9` shortcuts, negative samples) with ImageFolder (`folder_cls`) and CSV (`csv_cls`) ZIP export.
  - Dataset Import for YOLO Detection and COCO Detection ZIP archives with preview and token confirmation.
  - Deterministic seed-based Train / Validation / optional Test splitting.
  - Advanced Dataset Quality Control: 64-bit DCT pHash near-duplicate detection, cross-split leakage alerts, class imbalance, unused/missing-in-train classes, tiny/overlapping boxes, and inconsistent similar-item labels.
  - Bilingual English & Turkish UI, persistent Light & Dark theme, and status/split/class filtering.
  - Portable Windows x64 installer, double-click launch/stop scripts (`Install-Labelvion.cmd`, `Labelvion.cmd`, `Stop-Labelvion.cmd`), automatic pre-upgrade backup, PowerShell 5.1 & 7+ compatibility.
- **Text Annotation (Stage 7):**
  - Text Classification, built-in Sentiment Analysis template (`Positive` / `Negative` / `Neutral` with Turkish display labels `Olumlu` / `Olumsuz` / `Nötr`), and Text Span Annotation (NER).
  - UTF-8 TXT (document/line modes) and CSV multi-file drag-and-drop import with preview, deduplication, and LF normalization.
  - Exact canonical 0-based Unicode code-point `[start, end)` span contract across Python and JavaScript (verified with Turkish characters, emojis, ZWJ sequences, combining marks, and newlines).
  - Formula-injection-safe Text CSV (`csv_text`) and versioned Labelvion JSON v1.0 (`openlabel_json`) ZIP export.
- **Optional Local AI Auto-Labeling (Stage 8):**
  - Modular ONNX Runtime architecture (`ModelManifest` v1.0, `ModelAdapter` registry, bounded LRU session cache, background job manager, isolated `ai_suggestions` table).
  - Bilingual Model Manager (`#/models`) with 7 verified open-license ready-catalog models (`RT-DETR`, `MobileSAM`, `SAM 2.1`, `MobileNetV3`, `Multilingual MiniLM XNLI`, `mBERT NER`, `Multilingual Sentiment`), consent-gated SHA-256 downloads, cancel/cleanup, enable/disable/default/delete, and offline operation.
  - Custom ONNX model import with protobuf security inspection and controlled test inference.
  - Unified human-in-the-loop AI Suggestion Review (approve, reject, remap class, edit coordinates/spans, bulk actions, confidence filter, stale-revision `409 suggestion_stale` guard).
  - Mandatory CPU support with optional Windows DirectML/CUDA selection, safe CPU fallback, memory limit, and explicit model unloading.
- **Pre-Release Audit Fixes:**
  - Fixed SAM 2.1 ONNX decoder output resolution to look up `pred_masks` and `iou_scores` by tensor name rather than positional index (verified pixel-exact point & box segmentation).
  - Hardened model download redirect validation (SSRF prevention), max-byte streaming cap, and offline network error reporting (`model_download_network_error`).
  - Added strict image-bounds and code-point-bounds validation on pending suggestion payload edits.
  - Aligned catalog model language metadata with exact upstream Hugging Face model cards and expanded `.gitignore` for local model weights.

### Fixed

- Model updates use a per-model process lock and an atomic swap journal. Recovery reads the on-disk phase. If writing the commit marker fails, it restores the previous model files and SQLite record. If recovery cannot finish, it retains the journal and backup and blocks further changes to that model.
- The Windows installer writes the recovery plan before moving live files. It verifies the required backups before restoring, restores from copies, and stops a new update when previous recovery cannot be verified. The journal and recoverable backup remain available for a retry. Recovery tests cover interrupted swaps and rollback, a missing primary journal, and a process exit after the commit marker is written.

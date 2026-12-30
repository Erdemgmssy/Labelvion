# Labelvion AI Auto-Labeling Guide

Labelvion includes an optional, modular, 100% local ONNX Runtime AI auto-labeling subsystem.

- **Optional:** Labelvion starts and operates normally for all image and text labeling tasks even when ONNX Runtime or AI models are not installed.
- **Private & Local:** No images, texts, labels, or telemetry are ever sent to external APIs or cloud services.
- **Consent-gated Downloads:** Models are never downloaded automatically at installation time or bundled inside the app package. Every download displays size, license, and source upfront, requires explicit user confirmation, and verifies SHA-256 checksums before activation.
- **Offline After Download:** Once downloaded into the local models directory (`%LOCALAPPDATA%\Labelvion\models` or `LABELVION_MODELS_DIR`), models run completely offline.

---

## 1. Installing the Optional AI Runtime (Windows)

The core application uses `backend/requirements/windows-x64.txt`. To enable local ONNX Runtime inference on Windows x64 (Python 3.13):

```powershell
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r backend\requirements\ai-windows-x64.txt
```

### Optional Windows GPU Acceleration

CPU execution (`CPUExecutionProvider`) is always supported and acts as the automatic fallback. If you want GPU acceleration on Windows, install **one** optional provider package instead of `onnxruntime`:

- **Windows DirectML (AMD / Intel / NVIDIA GPUs):** `onnxruntime-directml==1.24.4` (MIT)
- **NVIDIA CUDA (requires CUDA + cuDNN runtime):** `onnxruntime-gpu==1.32.0` (MIT)

In **AI Models → Local hardware & runtime**, choose `Auto`, `CPU only`, `DirectML`, or `CUDA`. If a requested GPU provider is unavailable, Labelvion safely falls back to CPU and reports it in the UI.

---

## 2. Using the Model Manager (`#/models`)

Open **AI Models** from the top navigation bar to view the offline model catalog and your installed models.

Each model card shows:
- Model name, version, adapter, and description
- Supported tasks and fixed-class vs zero-shot mode
- Exact disk size (MB), code/weight licenses, and upstream source
- Supported languages, classes, and hardware requirements (RAM / GPU / CPU)
- Install, enabled, default, and memory-loaded status

Available actions:
- **Download:** Displays model size and license in a confirmation dialog, streams with a progress bar, supports **Cancel download**, cleans up partial `.part` files on cancellation/failure, and verifies SHA-256 digests.
- **Enable / Disable:** Control whether a model appears in editors without deleting its weights.
- **Set default:** Pick the default model per task type.
- **Update / Delete:** Re-download when a newer catalog version is released or remove weights from disk.
- **Details & Export manifest JSON:** Inspect exact file metadata, classes, and export the versioned manifest JSON (`schema_version: "1.0"`).
- **Unload models:** Immediately release loaded ONNX sessions from RAM.

---

## 3. Ready Model Catalog

All ready-catalog models have verified open licenses permitting commercial use and commit-pinned Hugging Face revisions with SHA-256 checksums:

| Model ID | Task | Adapter | Upstream Source | License | Size | Classes / Languages |
|---|---|---|---|---|---|---|
| `rtdetr-r18vd-int8` | Object detection | `rtdetr_det` | `PekingU/rtdetr_r18vd` | Apache-2.0 | 21.7 MB | 80 COCO classes |
| `mobilesam-vit-t` | Polygon segmentation | `sam_segment` | `ChaoningZhang/MobileSAM` | Apache-2.0 | 44.5 MB | Point / box prompts |
| `sam21-hiera-tiny-int8` | Polygon segmentation | `sam_segment` | `facebook/sam2.1-hiera-tiny` | Apache-2.0 | 62.0 MB | Point / box prompts |
| `mobilenetv3-small-in1k` | Image classification | `image_classifier` | `timm/mobilenetv3_small_100.lamb_in1k` | Apache-2.0 | 10.3 MB | 1,000 ImageNet-1K classes |
| `multilingual-minilm-xnli-int8` | Text classification / Sentiment | `zero_shot_nli` | `MoritzLaurer/multilingual-MiniLMv2-L6-mnli-xnli` | MIT | 124.5 MB | User-defined classes (zero-shot); 15 XNLI languages (`tr`, `en`, `ar`, `bg`, `de`, `el`, `es`, `fr`, `hi`, `ru`, `sw`, `th`, `ur`, `vi`, `zh`) |
| `mbert-ner-hrl-int8` | NER / Span annotation | `token_ner` | `Davlan/bert-base-multilingual-cased-ner-hrl` | AFL-3.0 | 181.4 MB | `PER`, `ORG`, `LOC`, `DATE`; 10 HRL training languages (`ar`, `de`, `en`, `es`, `fr`, `it`, `lv`, `nl`, `pt`, `zh`) + zero-shot transfer |
| `multilingual-sentiment-int8` | Sentiment analysis | `sequence_classifier` | `tabularisai/multilingual-sentiment-analysis` | Apache-2.0 | 138.8 MB | `Positive`, `Negative`, `Neutral`; 23 card-listed languages (including `en` and `tr`) |

**Excluded candidates (documented):**
- `Babelscape/wikineural-multilingual-ner` was excluded due to its non-commercial `CC-BY-NC-SA-4.0` license.
- `cardiffnlp/twitter-xlm-roberta-base-sentiment` and `savasy/bert-base-turkish-sentiment-cased` were excluded because their Hugging Face cards lack an explicit weight license. Use `multilingual-sentiment-int8` (Apache-2.0) or `multilingual-minilm-xnli-int8` (MIT, trained on Turkish XNLI) instead.

---

## 4. Importing Your Own ONNX Model

Click **+ Add custom ONNX model** in **AI Models**:
1. Optionally load a versioned JSON manifest (`schema_version: "1.0"`, see [AI_MANIFEST_SCHEMA.md](AI_MANIFEST_SCHEMA.md)).
2. Specify model ID, name, version, task type, compatible adapter (`rtdetr_det`, `yolo_det`, `image_classifier`, `sam_segment`, `zero_shot_nli`, `sequence_classifier`, `token_ner`), class names, input dimensions, threshold, and license.
3. Select a self-contained `.onnx` file (plus `tokenizer.json` for text adapters and optional `config.json`).
4. Click **Validate & import**. Labelvion inspects the ONNX protobuf structure, rejects pickle/Python/executable files, blocks custom untrusted operator domains and external disk tensor paths, and executes a controlled synthetic test inference before activating the model.

---

## 5. Auto-Labeling & Suggestion Review

- **Single-item & Batch:** Run AI suggestions directly inside the Image Editor, Text Editor, Image Gallery, or Text List.
- **Visual separation:** Pending suggestions appear with dashed outlines/highlights and confidence badges, separate from manual annotations.
- **Strict human-in-the-loop safety:**
  - Unapproved suggestions **never** become saved annotations and **never** enter exported datasets (YOLO, COCO, CSV, Labelvion JSON).
  - Approving a suggestion never overwrites existing manual boxes, polygons, or spans.
  - Suggestions track the item's revision (`target_revision`); if the item was manually modified afterward, applying stale suggestions is blocked (`409 suggestion_stale`) until regenerated.
  - Every suggestion supports class remapping, inline coordinate/offset editing, confidence filtering, individual approve/reject, and bulk approve/reject.

---

## 6. Hardware Requirements & Troubleshooting

| Workload | Minimum RAM | Recommended RAM | Disk Space |
|---|---|---|---|
| Vision (`MobileNetV3`, `RT-DETR`) | 4 GB | 8 GB | 50–100 MB |
| Promptable Segmentation (`MobileSAM`, `SAM 2.1`) | 4 GB | 8–16 GB | 50–150 MB |
| Multilingual NLP (`MiniLM XNLI`, `Sentiment`, `mBERT NER`) | 4 GB | 8–16 GB | 150–400 MB |

### Common Issues
- **`ONNX Runtime not installed`:** Install optional packages with `pip install --only-binary=:all: -r backend\requirements\ai-windows-x64.txt`.
- **`Selected GPU provider unavailable`:** Standard `onnxruntime` only provides CPU. Install `onnxruntime-directml` or `onnxruntime-gpu` if you want GPU execution.
- **`SHA-256 checksum mismatch`:** Incomplete or corrupted download was automatically discarded. Retry the download when your connection is stable.
- **`ai_out_of_memory`:** Keep **Loaded model limit** set to `1`, click **Unload models**, or use an INT8 quantized model.
- **`external_data_not_allowed`:** Re-export your custom ONNX model as a single self-contained `.onnx` file (without external `.onnx_data` tensor references).

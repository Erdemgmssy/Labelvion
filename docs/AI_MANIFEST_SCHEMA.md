# Labelvion AI Model Manifest Schema (`1.0`)

Every model in Labelvion (both ready-catalog entries and user-imported custom ONNX models) is described by a versioned JSON manifest validated by `backend/labelvion/ai/manifest.py`.

## Top-Level Fields

| Field | Type | Required | Description |
|---|---|---|---|
| `schema_version` | `"1.0"` | Yes | Fixed manifest schema version. |
| `id` | `string` | Yes | Unique slug (`^[a-z0-9][a-z0-9._-]{1,63}$`). Catalog IDs are reserved. |
| `name` | `string` | Yes | Human-readable model name (1–120 chars). |
| `version` | `string` | Yes | Semantic or release version (e.g. `"1.0.0"`). |
| `description_en` | `string` | No | English summary shown in Model Manager. |
| `description_tr` | `string` | No | Turkish summary shown in Model Manager. |
| `task_type` | `enum` | Yes | Primary task: `object_detection`, `polygon_segmentation`, `image_classification`, `text_classification`, `span_annotation`, or `sentiment_analysis`. |
| `supported_tasks` | `list[enum]` | No | Additional compatible tasks (defaults to `[task_type]`). |
| `adapter` | `string` | Yes | Registered adapter ID (`rtdetr_det`, `yolo_det`, `image_classifier`, `sam_segment`, `zero_shot_nli`, `sequence_classifier`, `token_ner`). |
| `license` | `string` | Yes | SPDX license identifier or custom license string. |
| `weight_license` | `string \| null` | No | Trained weights license when separate from code license. |
| `commercial_use` | `bool` | No | Whether weights permit commercial usage (default `true`). |
| `source` | `string` | Yes | Origin URL or `"local-custom-onnx"`. |
| `languages` | `list[string]` | No | Supported BCP-47 language codes (e.g. `["tr", "en"]`). |
| `classes` | `list[string]` | No | Ordered class names (or fallback when `config.json` lacks `id2label`). |
| `fixed_classes` | `bool` | No | `true` for fixed pretrained classes; `false` for zero-shot / promptable models. |
| `prompt_modes` | `list["point" \| "box"]` | No | Supported interactive prompt types (for `sam_segment`). |
| `preprocessing` | `object` | No | `input_width`, `input_height`, `input_dtype`, `color_format`, `scale`, `mean`, `std`, `max_length`, `extra`. |
| `postprocessing` | `object` | No | `output_format`, `confidence_threshold`, `nms_iou_threshold`, `top_k`, `label_map`, `hypothesis_template`, `extra`. |
| `hardware` | `object` | No | `min_ram_gb`, `min_vram_gb`, `disk_mb`, `supports_cpu`, `supports_gpu`. |

## Example 1 — Custom YOLOX Object Detector

```json
{
  "schema_version": "1.0",
  "id": "custom-safety-yolox",
  "name": "Safety Gear YOLOX",
  "version": "1.0.0",
  "description_en": "Detects hardhats and safety vests.",
  "description_tr": "Baret ve güvenlik yeleği tespiti.",
  "task_type": "object_detection",
  "supported_tasks": ["object_detection"],
  "adapter": "yolo_det",
  "license": "Apache-2.0",
  "source": "local-custom-onnx",
  "classes": ["helmet", "vest"],
  "fixed_classes": true,
  "preprocessing": {
    "input_width": 640,
    "input_height": 640,
    "input_dtype": "float32",
    "color_format": "RGB",
    "scale": 0.00392156862745098
  },
  "postprocessing": {
    "output_format": "default",
    "confidence_threshold": 0.35,
    "nms_iou_threshold": 0.45
  }
}
```

## Example 2 — Custom Multilingual NER Model

```json
{
  "schema_version": "1.0",
  "id": "custom-tr-ner",
  "name": "Turkish News NER (ONNX)",
  "version": "1.0.0",
  "task_type": "span_annotation",
  "supported_tasks": ["span_annotation"],
  "adapter": "token_ner",
  "license": "MIT",
  "source": "local-custom-onnx",
  "languages": ["tr", "en"],
  "classes": ["PER", "ORG", "LOC"],
  "fixed_classes": true,
  "preprocessing": {
    "input_dtype": "int64",
    "max_length": 256
  },
  "postprocessing": {
    "output_format": "bio_spans",
    "confidence_threshold": 0.5
  }
}
```

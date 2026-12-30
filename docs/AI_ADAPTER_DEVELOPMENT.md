# OpenLabel AI Adapter Development & Extensibility Guide

OpenLabel's AI subsystem (`backend/openlabel/ai/`) is intentionally modular so new models and model architectures can be added without rewriting editors, database schemas, or exporters.

## Three Supported Ways to Add Models

1. **Ready Model Catalog Update (OpenLabel Maintainers)**  
   Add a verified, commercially-permissive ONNX entry to `READY_CATALOG` in `backend/openlabel/ai/catalog.py` with:
   - Pinned Hugging Face commit SHA (`revision`)
   - Exact byte sizes and SHA-256 checksums for every file
   - Verified code license and weight license (`commercial_use=True`)
   - Bilingual descriptions (`description_en`, `description_tr`)
   - Hardware requirements (`min_ram_gb`, `min_vram_gb`, `disk_mb`, `supports_cpu`, `supports_gpu`)

2. **User Custom ONNX Import (End Users — No Code Required)**  
   Users can import any compatible self-contained `.onnx` model (plus optional `tokenizer.json` and `config.json`) via **AI Models → Add custom ONNX model** or a versioned JSON manifest (`schema_version: "1.0"`). See [AI_MANIFEST_SCHEMA.md](AI_MANIFEST_SCHEMA.md).

3. **New Model Architecture Adapter (Developers)**  
   When a new model family uses a different tensor contract or pre/post-processing pipeline, implement a subclass of `ModelAdapter` and register it in `AdapterRegistry`.

## Implementing a New `ModelAdapter`

1. Create or extend a module under `backend/openlabel/ai/adapters/`:

```python
from openlabel.ai.adapters.base import AdapterValidationResult, ModelAdapter, PredictionItem, inspect_sessions
from openlabel.ai.manifest import ModelManifest
from openlabel.ai.runtime import LoadedModelBundle


class MyNewDetectorAdapter(ModelAdapter):
    adapter_id = "my_new_det"
    display_name = "My New Detector (ONNX)"
    supported_tasks = frozenset({"object_detection"})
    requires_tokenizer = False
    supports_prompts = False

    def predict_image(self, manifest: ModelManifest, bundle: LoadedModelBundle, image_bgr, *, threshold, candidate_labels=None, prompt=None):
        # 1. Preprocess image_bgr -> numpy tensor matching session inputs
        # 2. Run bundle.sessions["model"].run(None, feed)
        # 3. Clamp coordinates strictly into [0, width] x [0, height]
        # 4. Return list[PredictionItem]
        return []

    def validate_and_test(self, manifest: ModelManifest, bundle: LoadedModelBundle) -> AdapterValidationResult:
        inputs, outputs = inspect_sessions(bundle.sessions)
        # Validate expected input/output ranks and run a synthetic dummy pass
        return AdapterValidationResult(valid=True, inputs=inputs, outputs=outputs, provider=bundle.provider)
```

2. Register the adapter in `build_default_registry()` inside `backend/openlabel/ai/adapters/__init__.py`:

```python
registry.register(MyNewDetectorAdapter())
```

3. Add unit tests in `backend/tests/` verifying:
   - Controlled test inference (`validate_and_test`)
   - Output geometry/offset invariants (clamped coordinates, valid positive-area polygons, or exact 0-based Unicode code-point text spans)
   - Rejection of incompatible I/O tensors

## Security Boundaries

- **No user-uploaded executable plugins:** OpenLabel never loads arbitrary Python code, `.pkl`/pickle files, native binaries, or custom ONNX operator domains from user imports.
- **No external tensor reads in custom uploads:** Custom `.onnx` models referencing external disk paths (`data_location == EXTERNAL`) are rejected by `backend/openlabel/ai/security.py`.
- **No automatic writes to annotations:** Adapters return `PredictionItem` objects only. They are stored in `ai_suggestions` and require explicit user approval before modifying real labels.

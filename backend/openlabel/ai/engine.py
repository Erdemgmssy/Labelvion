import time
from typing import Any

import numpy as np

from openlabel.ai.adapters import AdapterRegistry, PredictionItem
from openlabel.ai.manager import ModelManager
from openlabel.ai.runtime import LoadedModelBundle, ModelSessionCache
from openlabel.api.errors import ApiError


class InferenceEngine:
    def __init__(self, manager: ModelManager, cache: ModelSessionCache, registry: AdapterRegistry) -> None:
        self.manager = manager
        self.cache = cache
        self.registry = registry

    def _load_for_inference(self, model_id: str) -> tuple[Any, Any, LoadedModelBundle]:
        manifest, model_dir, row = self.manager.get_installed_model(model_id)
        if not row["enabled"]:
            raise ApiError(409, "model_disabled")
        adapter = self.registry.get(manifest.adapter)
        if adapter is None:
            raise ApiError(422, "unknown_model_adapter")
        onnx_paths, tokenizer_path, config_data = self.manager.resolve_model_paths(manifest, model_dir)
        settings = self.manager.get_settings()
        try:
            bundle = self.cache.load(
                manifest.id,
                onnx_paths,
                tokenizer_path=tokenizer_path,
                config_data=config_data,
                preferred_device=settings["preferred_device"],
            )
        except MemoryError as error:
            self.cache.unload_all()
            raise ApiError(507, "ai_out_of_memory") from error
        except RuntimeError as error:
            code = str(error)
            if code in {"ai_runtime_unavailable", "tokenizers_unavailable"}:
                raise ApiError(503, code) from error
            if "memory" in code.lower() or "bad_alloc" in code.lower():
                self.cache.unload_all()
                raise ApiError(507, "ai_out_of_memory") from error
            raise ApiError(500, "model_load_failed") from error
        except Exception as error:
            if "memory" in str(error).lower() or "bad_alloc" in str(error).lower():
                self.cache.unload_all()
                raise ApiError(507, "ai_out_of_memory") from error
            raise ApiError(500, "model_load_failed") from error
        return manifest, adapter, bundle

    def predict_image(
        self,
        model_id: str,
        image_bgr: np.ndarray,
        *,
        threshold: float | None = None,
        candidate_labels: list[str] | None = None,
        prompt: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        manifest, adapter, bundle = self._load_for_inference(model_id)
        eff_threshold = manifest.postprocessing.confidence_threshold if threshold is None else float(threshold)
        start = time.perf_counter()
        try:
            items: list[PredictionItem] = adapter.predict_image(
                manifest,
                bundle,
                image_bgr,
                threshold=eff_threshold,
                candidate_labels=candidate_labels,
                prompt=prompt,
            )
        except MemoryError as error:
            self.cache.unload_all()
            raise ApiError(507, "ai_out_of_memory") from error
        except Exception as error:
            if "memory" in str(error).lower() or "bad_alloc" in str(error).lower():
                self.cache.unload_all()
                raise ApiError(507, "ai_out_of_memory") from error
            raise ApiError(500, "inference_failed") from error
        elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
        return {
            "predictions": items,
            "latency_ms": elapsed_ms,
            "provider": bundle.provider,
            "device": bundle.device,
            "fallback_to_cpu": bundle.fallback_to_cpu,
            "model_id": manifest.id,
            "model_version": manifest.version,
        }

    def predict_text(
        self,
        model_id: str,
        text: str,
        *,
        threshold: float | None = None,
        candidate_labels: list[str] | None = None,
    ) -> dict[str, Any]:
        manifest, adapter, bundle = self._load_for_inference(model_id)
        eff_threshold = manifest.postprocessing.confidence_threshold if threshold is None else float(threshold)
        start = time.perf_counter()
        try:
            items: list[PredictionItem] = adapter.predict_text(
                manifest,
                bundle,
                text,
                threshold=eff_threshold,
                candidate_labels=candidate_labels,
            )
        except MemoryError as error:
            self.cache.unload_all()
            raise ApiError(507, "ai_out_of_memory") from error
        except Exception as error:
            if "memory" in str(error).lower() or "bad_alloc" in str(error).lower():
                self.cache.unload_all()
                raise ApiError(507, "ai_out_of_memory") from error
            raise ApiError(500, "inference_failed") from error
        elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
        return {
            "predictions": items,
            "latency_ms": elapsed_ms,
            "provider": bundle.provider,
            "device": bundle.device,
            "fallback_to_cpu": bundle.fallback_to_cpu,
            "model_id": manifest.id,
            "model_version": manifest.version,
        }

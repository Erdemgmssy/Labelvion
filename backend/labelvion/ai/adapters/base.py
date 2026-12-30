from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from labelvion.ai.manifest import AiTaskType, ModelManifest
from labelvion.ai.runtime import LoadedModelBundle


@dataclass
class PredictionItem:
    task_type: AiTaskType
    label: str
    confidence: float
    payload: dict[str, Any]
    model_id: str
    model_version: str


@dataclass
class AdapterValidationResult:
    valid: bool
    inputs: list[dict[str, Any]] = field(default_factory=list)
    outputs: list[dict[str, Any]] = field(default_factory=list)
    provider: str = "CPUExecutionProvider"
    latency_ms: float = 0.0
    sample_count: int = 0
    error_code: str | None = None
    error_detail: str | None = None


def inspect_sessions(sessions: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    inputs: list[dict[str, Any]] = []
    outputs: list[dict[str, Any]] = []
    for role, session in sessions.items():
        for item in session.get_inputs():
            inputs.append({"role": role, "name": item.name, "shape": list(item.shape), "type": item.type})
        for item in session.get_outputs():
            outputs.append({"role": role, "name": item.name, "shape": list(item.shape), "type": item.type})
    return inputs, outputs


def softmax(logits: np.ndarray, axis: int = -1) -> np.ndarray:
    shifted = logits - np.max(logits, axis=axis, keepdims=True)
    exps = np.exp(shifted)
    return exps / np.sum(exps, axis=axis, keepdims=True)


def sigmoid(values: np.ndarray) -> np.ndarray:
    clipped = np.clip(values, -50.0, 50.0)
    return 1.0 / (1.0 + np.exp(-clipped))


def resolve_id2label(manifest: ModelManifest, config: dict[str, Any]) -> dict[int, str]:
    raw = config.get("id2label")
    if isinstance(raw, dict) and raw:
        parsed: dict[int, str] = {}
        for key, value in raw.items():
            try:
                parsed[int(key)] = str(value)
            except (TypeError, ValueError):
                continue
        if parsed:
            return parsed
    return {index: name for index, name in enumerate(manifest.classes)}


class ModelAdapter(ABC):
    adapter_id: str
    display_name: str
    supported_tasks: frozenset[str]
    requires_tokenizer: bool = False
    supports_prompts: bool = False

    def supports_task(self, task_type: str) -> bool:
        return task_type in self.supported_tasks

    def predict_image(
        self,
        manifest: ModelManifest,
        bundle: LoadedModelBundle,
        image_bgr: np.ndarray,
        *,
        threshold: float,
        candidate_labels: list[str] | None = None,
        prompt: dict[str, Any] | None = None,
    ) -> list[PredictionItem]:
        raise NotImplementedError(f"Adapter {self.adapter_id} does not support image inference.")

    def predict_text(
        self,
        manifest: ModelManifest,
        bundle: LoadedModelBundle,
        text: str,
        *,
        threshold: float,
        candidate_labels: list[str] | None = None,
    ) -> list[PredictionItem]:
        raise NotImplementedError(f"Adapter {self.adapter_id} does not support text inference.")

    @abstractmethod
    def validate_and_test(
        self,
        manifest: ModelManifest,
        bundle: LoadedModelBundle,
    ) -> AdapterValidationResult:
        """Validate session tensor contracts and execute a controlled synthetic test run."""


class AdapterRegistry:
    def __init__(self) -> None:
        self._adapters: dict[str, ModelAdapter] = {}

    def register(self, adapter: ModelAdapter) -> None:
        self._adapters[adapter.adapter_id] = adapter

    def get(self, adapter_id: str) -> ModelAdapter | None:
        return self._adapters.get(adapter_id)

    def list_adapters(self) -> list[dict[str, Any]]:
        return [
            {
                "id": adapter.adapter_id,
                "name": adapter.display_name,
                "supported_tasks": sorted(adapter.supported_tasks),
                "requires_tokenizer": adapter.requires_tokenizer,
                "supports_prompts": adapter.supports_prompts,
            }
            for adapter in self._adapters.values()
        ]

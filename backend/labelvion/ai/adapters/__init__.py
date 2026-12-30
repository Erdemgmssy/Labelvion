from labelvion.ai.adapters.base import AdapterRegistry, AdapterValidationResult, ModelAdapter, PredictionItem
from labelvion.ai.adapters.text import SequenceClassifierAdapter, TokenNerAdapter, ZeroShotNliAdapter
from labelvion.ai.adapters.vision import ImageClassifierAdapter, RtDetrAdapter, SamSegmentationAdapter, YoloDetectionAdapter


def build_default_registry() -> AdapterRegistry:
    registry = AdapterRegistry()
    registry.register(RtDetrAdapter())
    registry.register(YoloDetectionAdapter())
    registry.register(ImageClassifierAdapter())
    registry.register(SamSegmentationAdapter())
    registry.register(ZeroShotNliAdapter())
    registry.register(SequenceClassifierAdapter())
    registry.register(TokenNerAdapter())
    return registry


__all__ = [
    "AdapterRegistry",
    "AdapterValidationResult",
    "ModelAdapter",
    "PredictionItem",
    "build_default_registry",
]

from pathlib import PurePosixPath
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


MANIFEST_SCHEMA_VERSION = "1.0"

AiTaskType = Literal[
    "object_detection",
    "polygon_segmentation",
    "image_classification",
    "text_classification",
    "span_annotation",
    "sentiment_analysis",
]

ModelFileRole = Literal[
    "model",
    "encoder",
    "decoder",
    "external_data",
    "tokenizer",
    "config",
]

MODEL_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{1,63}$")
SHA256_PATTERN = re.compile(r"^[a-f0-9]{64}$")
ALLOWED_LOCAL_SUFFIXES = frozenset({".onnx", ".onnx_data", ".json"})


def safe_relative_filename(filename: str) -> str:
    cleaned = filename.replace("\\", "/").strip()
    if not cleaned or cleaned.startswith("/") or ":" in cleaned:
        raise ValueError("Filename must be a relative path without drive letters.")
    parts = PurePosixPath(cleaned).parts
    if not parts or any(part in {"", ".", ".."} for part in parts):
        raise ValueError("Filename cannot traverse parent directories.")
    name = parts[-1]
    if not any(name.lower().endswith(suffix) for suffix in ALLOWED_LOCAL_SUFFIXES):
        raise ValueError(f"Unsupported model asset extension: {name}")
    return "/".join(parts)


class ModelFileSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str = Field(min_length=1, max_length=200)
    role: ModelFileRole = "model"
    url: str | None = None
    size_bytes: int = Field(ge=0)
    sha256: str | None = None

    @field_validator("filename")
    @classmethod
    def check_filename(cls, value: str) -> str:
        return safe_relative_filename(value)

    @field_validator("sha256")
    @classmethod
    def check_sha256(cls, value: str | None) -> str | None:
        if value is not None and not SHA256_PATTERN.fullmatch(value.lower()):
            raise ValueError("sha256 must be a 64-character lowercase hex digest.")
        return value.lower() if value is not None else None


class HardwareRequirements(BaseModel):
    model_config = ConfigDict(extra="forbid")

    min_ram_gb: float = Field(default=2.0, gt=0, le=256)
    min_vram_gb: float | None = Field(default=None, ge=0, le=256)
    disk_mb: float = Field(default=50.0, gt=0, le=50_000)
    supports_cpu: bool = True
    supports_gpu: bool = True


class ModelTensorSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    inputs: list[str] = Field(default_factory=list)
    outputs: list[str] = Field(default_factory=list)


class ModelPreprocessing(BaseModel):
    model_config = ConfigDict(extra="forbid")

    input_width: int | None = Field(default=None, ge=16, le=4096)
    input_height: int | None = Field(default=None, ge=16, le=4096)
    input_dtype: Literal["float32", "uint8", "int64"] = "float32"
    color_format: Literal["RGB", "BGR"] = "RGB"
    scale: float = Field(default=1.0 / 255.0, gt=0)
    mean: list[float] = Field(default_factory=lambda: [0.0, 0.0, 0.0])
    std: list[float] = Field(default_factory=lambda: [1.0, 1.0, 1.0])
    max_length: int = Field(default=256, ge=16, le=4096)
    extra: dict[str, Any] = Field(default_factory=dict)


class ModelPostprocessing(BaseModel):
    model_config = ConfigDict(extra="forbid")

    output_format: str = "default"
    confidence_threshold: float = Field(default=0.35, ge=0.0, le=1.0)
    nms_iou_threshold: float = Field(default=0.45, ge=0.05, le=0.95)
    top_k: int = Field(default=3, ge=1, le=20)
    label_map: dict[str, str] = Field(default_factory=dict)
    hypothesis_template: str = "This text is about {}."
    extra: dict[str, Any] = Field(default_factory=dict)


class ModelManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0"] = MANIFEST_SCHEMA_VERSION
    id: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=1, max_length=120)
    version: str = Field(min_length=1, max_length=64)
    description_en: str = Field(default="", max_length=800)
    description_tr: str = Field(default="", max_length=800)
    task_type: AiTaskType
    supported_tasks: list[AiTaskType] = Field(default_factory=list)
    adapter: str = Field(min_length=1, max_length=64)
    license: str = Field(min_length=1, max_length=120)
    weight_license: str | None = Field(default=None, max_length=120)
    commercial_use: bool = True
    source: str = Field(min_length=1, max_length=300)
    upstream_repo: str | None = Field(default=None, max_length=300)
    revision: str | None = Field(default=None, max_length=128)
    languages: list[str] = Field(default_factory=list)
    classes: list[str] = Field(default_factory=list)
    fixed_classes: bool = True
    prompt_modes: list[Literal["point", "box"]] = Field(default_factory=list)
    files: list[ModelFileSpec] = Field(default_factory=list)
    hardware: HardwareRequirements = Field(default_factory=HardwareRequirements)
    tensors: ModelTensorSpec = Field(default_factory=ModelTensorSpec)
    preprocessing: ModelPreprocessing = Field(default_factory=ModelPreprocessing)
    postprocessing: ModelPostprocessing = Field(default_factory=ModelPostprocessing)

    @field_validator("id")
    @classmethod
    def check_model_id(cls, value: str) -> str:
        if not MODEL_ID_PATTERN.fullmatch(value):
            raise ValueError("Model id must match ^[a-z0-9][a-z0-9._-]{1,63}$.")
        return value

    def total_size_bytes(self) -> int:
        return sum(item.size_bytes for item in self.files)

    def effective_tasks(self) -> list[AiTaskType]:
        if self.supported_tasks:
            return list(self.supported_tasks)
        return [self.task_type]

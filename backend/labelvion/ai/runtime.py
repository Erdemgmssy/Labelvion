from collections import OrderedDict
import ctypes
from dataclasses import dataclass
import gc
import os
from pathlib import Path
import sys
import threading
from typing import Any


DevicePreference = str  # "auto" | "cpu" | "directml" | "cuda"


def _import_ort() -> Any | None:
    try:
        import onnxruntime as ort  # type: ignore[import-not-found]
        return ort
    except Exception:
        return None


def _import_tokenizers() -> Any | None:
    try:
        import tokenizers  # type: ignore[import-not-found]
        return tokenizers
    except Exception:
        return None


def process_rss_mb() -> float | None:
    if sys.platform == "win32":
        try:
            class _MemoryCounters(ctypes.Structure):
                _fields_ = [
                    ("cb", ctypes.c_ulong),
                    ("PageFaultCount", ctypes.c_ulong),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            counters = _MemoryCounters()
            counters.cb = ctypes.sizeof(counters)
            kernel32 = ctypes.windll.kernel32
            psapi = ctypes.windll.psapi
            kernel32.GetCurrentProcess.restype = ctypes.c_void_p
            psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong]
            psapi.GetProcessMemoryInfo.restype = ctypes.c_int
            handle = kernel32.GetCurrentProcess()
            if psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
                return round(counters.WorkingSetSize / (1024 * 1024), 1)
        except Exception:
            return None
    return None


def available_providers() -> list[str]:
    ort = _import_ort()
    if ort is None:
        return []
    try:
        return list(ort.get_available_providers())
    except Exception:
        return []


def resolve_providers(preferred_device: str, providers: list[str] | None = None) -> tuple[list[str], str, bool]:
    """Return (ort_provider_list, resolved_device_name, fell_back_to_cpu)."""
    available = available_providers() if providers is None else list(providers)
    has_cuda = "CUDAExecutionProvider" in available
    has_dml = "DmlExecutionProvider" in available

    if preferred_device == "cuda":
        if has_cuda:
            return ["CUDAExecutionProvider", "CPUExecutionProvider"], "cuda", False
        return ["CPUExecutionProvider"], "cpu", True
    if preferred_device == "directml":
        if has_dml:
            return ["DmlExecutionProvider", "CPUExecutionProvider"], "directml", False
        return ["CPUExecutionProvider"], "cpu", True
    if preferred_device == "cpu":
        return ["CPUExecutionProvider"], "cpu", False

    # auto: prefer CUDA -> DirectML -> CPU
    if has_cuda:
        return ["CUDAExecutionProvider", "CPUExecutionProvider"], "cuda", False
    if has_dml:
        return ["DmlExecutionProvider", "CPUExecutionProvider"], "directml", False
    return ["CPUExecutionProvider"], "cpu", False


@dataclass
class LoadedModelBundle:
    model_id: str
    sessions: dict[str, Any]
    tokenizer: Any | None
    config: dict[str, Any]
    provider: str
    device: str
    fallback_to_cpu: bool


class ModelSessionCache:
    """Thread-safe bounded LRU cache for ONNX Runtime sessions."""

    def __init__(self, max_loaded: int = 1):
        self._lock = threading.RLock()
        self._bundles: OrderedDict[str, LoadedModelBundle] = OrderedDict()
        self._max_loaded = max(1, min(4, max_loaded))

    @property
    def max_loaded(self) -> int:
        with self._lock:
            return self._max_loaded

    def set_max_loaded(self, limit: int) -> None:
        with self._lock:
            self._max_loaded = max(1, min(4, limit))
            while len(self._bundles) > self._max_loaded:
                self._bundles.popitem(last=False)
            gc.collect()

    def loaded_model_ids(self) -> list[str]:
        with self._lock:
            return list(self._bundles.keys())

    def get(self, model_id: str, preferred_device: str) -> LoadedModelBundle | None:
        with self._lock:
            bundle = self._bundles.get(model_id)
            if bundle is None:
                return None
            _, target_device, _ = resolve_providers(preferred_device)
            if bundle.device != target_device:
                del self._bundles[model_id]
                gc.collect()
                return None
            self._bundles.move_to_end(model_id)
            return bundle

    def load(
        self,
        model_id: str,
        model_files: dict[str, Path],
        *,
        tokenizer_path: Path | None = None,
        config_data: dict[str, Any] | None = None,
        preferred_device: str = "auto",
    ) -> LoadedModelBundle:
        ort = _import_ort()
        if ort is None:
            raise RuntimeError("ai_runtime_unavailable")

        with self._lock:
            existing = self.get(model_id, preferred_device)
            if existing is not None:
                return existing

            while len(self._bundles) >= self._max_loaded:
                self._bundles.popitem(last=False)
            gc.collect()

            providers, resolved_device, fell_back = resolve_providers(preferred_device)
            options = ort.SessionOptions()
            cpu_count = os.cpu_count() or 4
            options.intra_op_num_threads = max(1, min(4, cpu_count // 2 or 1))
            options.inter_op_num_threads = 1
            options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_BASIC
            options.enable_mem_pattern = "DmlExecutionProvider" not in providers
            if "DmlExecutionProvider" in providers:
                options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL

            sessions: dict[str, Any] = {}
            actual_provider = "CPUExecutionProvider"
            for role, file_path in model_files.items():
                try:
                    session = ort.InferenceSession(str(file_path), sess_options=options, providers=providers)
                except Exception:
                    if providers != ["CPUExecutionProvider"]:
                        session = ort.InferenceSession(
                            str(file_path),
                            sess_options=options,
                            providers=["CPUExecutionProvider"],
                        )
                        resolved_device = "cpu"
                        fell_back = True
                    else:
                        raise
                active_list = session.get_providers()
                if active_list:
                    actual_provider = active_list[0]
                sessions[role] = session

            tokenizer = None
            if tokenizer_path is not None and tokenizer_path.is_file():
                tok_mod = _import_tokenizers()
                if tok_mod is None:
                    raise RuntimeError("tokenizers_unavailable")
                tokenizer = tok_mod.Tokenizer.from_file(str(tokenizer_path))
                if hasattr(tokenizer, "compile"):
                    tokenizer = tokenizer.compile()

            bundle = LoadedModelBundle(
                model_id=model_id,
                sessions=sessions,
                tokenizer=tokenizer,
                config=config_data or {},
                provider=actual_provider,
                device=resolved_device,
                fallback_to_cpu=fell_back,
            )
            self._bundles[model_id] = bundle
            return bundle

    def unload(self, model_id: str) -> bool:
        with self._lock:
            removed = self._bundles.pop(model_id, None) is not None
            if removed:
                gc.collect()
            return removed

    def unload_all(self) -> int:
        with self._lock:
            count = len(self._bundles)
            self._bundles.clear()
            if count:
                gc.collect()
            return count


def runtime_status(cache: ModelSessionCache, preferred_device: str = "auto") -> dict[str, Any]:
    ort = _import_ort()
    tok = _import_tokenizers()
    providers = available_providers()
    _, active_device, fallback = resolve_providers(preferred_device, providers)
    gpu_providers = [p for p in providers if p in {"CUDAExecutionProvider", "DmlExecutionProvider"}]
    return {
        "ort_available": ort is not None,
        "ort_version": getattr(ort, "__version__", None),
        "tokenizers_available": tok is not None,
        "tokenizers_version": getattr(tok, "__version__", None),
        "available_providers": providers,
        "gpu_providers": gpu_providers,
        "preferred_device": preferred_device,
        "active_device": active_device,
        "fallback_to_cpu": fallback,
        "max_loaded_models": cache.max_loaded,
        "loaded_models": cache.loaded_model_ids(),
        "memory_rss_mb": process_rss_mb(),
    }

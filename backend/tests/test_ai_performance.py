import json
from pathlib import Path
import time

import cv2
from fastapi.testclient import TestClient
import numpy as np

from openlabel.ai import runtime
from openlabel.main import create_app
from tests.onnx_helpers import build_constant_classifier_onnx


HEADERS = {"Origin": "http://127.0.0.1", "X-OpenLabel-Client": "web"}


def _png_bytes(seed: int) -> bytes:
    img = np.full((64, 64, 3), (seed % 255, (seed * 3) % 255, (seed * 7) % 255), dtype=np.uint8)
    ok, buf = cv2.imencode(".png", img)
    assert ok
    return bytes(buf)


def test_hardware_settings_cache_eviction_and_unload(tmp_path: Path) -> None:
    app = create_app(tmp_path / "data", models_directory=tmp_path / "models")
    with TestClient(app, base_url="http://127.0.0.1") as client:
        # Request CUDA on CPU-only runtime -> safe fallback to CPU reported clearly
        upd = client.put("/api/v1/ai/settings", headers=HEADERS, json={"preferred_device": "cuda", "max_loaded_models": 1})
        assert upd.status_code == 200
        hw = upd.json()["hardware"]
        assert hw["preferred_device"] == "cuda"
        if "CUDAExecutionProvider" not in hw["available_providers"]:
            assert hw["active_device"] == "cpu"
            assert hw["fallback_to_cpu"] is True

        # Switch back to CPU explicitly
        client.put("/api/v1/ai/settings", headers=HEADERS, json={"preferred_device": "cpu", "max_loaded_models": 1})

        # Create project + 1 image + 2 custom models to verify LRU eviction when max_loaded_models=1
        proj = client.post("/api/v1/projects", json={"name": "Perf", "task_type": "image_classification"}, headers=HEADERS).json()
        pid = proj["id"]
        client.post(f"/api/v1/projects/{pid}/labels", json={"name": "cat"}, headers=HEADERS)
        aid = client.post(
            f"/api/v1/projects/{pid}/assets",
            headers=HEADERS,
            files=[("files", ("p.png", _png_bytes(1), "image/png"))],
        ).json()[0]["asset_id"]

        for mid in ("perf-cls-a", "perf-cls-b"):
            manifest = {
                "schema_version": "1.0",
                "id": mid,
                "name": mid,
                "version": "1.0.0",
                "task_type": "image_classification",
                "adapter": "image_classifier",
                "license": "MIT",
                "classes": ["cat", "dog"],
                "preprocessing": {"input_width": 32, "input_height": 32},
            }
            r = client.post(
                "/api/v1/ai/models/custom",
                headers=HEADERS,
                data={"manifest": json.dumps(manifest)},
                files={"model_file": (f"{mid}.onnx", build_constant_classifier_onnx((3.0, -1.0), size=32), "application/octet-stream")},
            )
            assert r.status_code == 201

        # Load model A via inference
        r_a = client.post(
            f"/api/v1/projects/{pid}/ai/predict",
            headers=HEADERS,
            json={"target_type": "asset", "target_id": aid, "model_id": "perf-cls-a"},
        )
        assert r_a.status_code == 200
        assert client.get("/api/v1/ai/hardware").json()["loaded_models"] == ["perf-cls-a"]

        # Load model B -> model A must be evicted automatically (max_loaded_models == 1)
        r_b = client.post(
            f"/api/v1/projects/{pid}/ai/predict",
            headers=HEADERS,
            json={"target_type": "asset", "target_id": aid, "model_id": "perf-cls-b"},
        )
        assert r_b.status_code == 200
        assert client.get("/api/v1/ai/hardware").json()["loaded_models"] == ["perf-cls-b"]

        # Explicit unload clears memory
        unl = client.post("/api/v1/ai/unload", headers=HEADERS, json={})
        assert unl.status_code == 200 and unl.json()["unloaded"] == 1
        assert client.get("/api/v1/ai/hardware").json()["loaded_models"] == []


def test_batch_job_cancellation_and_oom_containment(tmp_path: Path, monkeypatch) -> None:
    app = create_app(tmp_path / "data", models_directory=tmp_path / "models")
    with TestClient(app, base_url="http://127.0.0.1") as client:
        proj = client.post("/api/v1/projects", json={"name": "BatchCancel", "task_type": "image_classification"}, headers=HEADERS).json()
        pid = proj["id"]
        client.post(f"/api/v1/projects/{pid}/labels", json={"name": "cat"}, headers=HEADERS)
        files = [("files", (f"img_{i}.png", _png_bytes(i + 10), "image/png")) for i in range(6)]
        assets = client.post(f"/api/v1/projects/{pid}/assets", headers=HEADERS, files=files).json()
        first_id = assets[0]["asset_id"]

        manifest = {
            "schema_version": "1.0",
            "id": "cancel-cls",
            "name": "Cancel Cls",
            "version": "1.0.0",
            "task_type": "image_classification",
            "adapter": "image_classifier",
            "license": "MIT",
            "classes": ["cat", "dog"],
            "preprocessing": {"input_width": 32, "input_height": 32},
        }
        assert client.post(
            "/api/v1/ai/models/custom",
            headers=HEADERS,
            data={"manifest": json.dumps(manifest)},
            files={"model_file": ("c.onnx", build_constant_classifier_onnx((3.0, -1.0), size=32), "application/octet-stream")},
        ).status_code == 201

        # Slow down inference slightly so we can deterministically cancel mid-batch
        engine = app.state.ai_services["engine"]
        original_predict = engine.predict_image

        def slow_predict(*args, **kwargs):
            time.sleep(0.08)
            return original_predict(*args, **kwargs)

        monkeypatch.setattr(engine, "predict_image", slow_predict)
        job = client.post(f"/api/v1/projects/{pid}/ai/batch", headers=HEADERS, json={"model_id": "cancel-cls"}).json()
        time.sleep(0.05)
        client.post(f"/api/v1/ai/jobs/{job['id']}/cancel", headers=HEADERS)
        deadline = time.time() + 5.0
        final_job = job
        while time.time() < deadline:
            final_job = client.get(f"/api/v1/ai/jobs/{job['id']}").json()
            if final_job["status"] in {"cancelled", "completed", "failed"}:
                break
            time.sleep(0.04)
        assert final_job["status"] == "cancelled"
        assert (final_job["result"] or {}).get("processed", 0) < 6

        # Simulate MemoryError during inference -> clean 507 ai_out_of_memory and cache cleared
        monkeypatch.setattr(engine, "predict_image", original_predict)
        adapter = app.state.ai_services["registry"].get("image_classifier")

        def boom(*_args, **_kwargs):
            raise MemoryError("Simulated OOM")

        monkeypatch.setattr(adapter, "predict_image", boom)
        oom = client.post(
            f"/api/v1/projects/{pid}/ai/predict",
            headers=HEADERS,
            json={"target_type": "asset", "target_id": first_id, "model_id": "cancel-cls"},
        )
        assert oom.status_code == 507
        assert oom.json()["code"] == "ai_out_of_memory"
        assert client.get("/api/v1/ai/hardware").json()["loaded_models"] == []


def test_app_operates_normally_when_ai_runtime_is_absent(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(runtime, "_import_ort", lambda: None)
    app = create_app(tmp_path / "data", models_directory=tmp_path / "models")
    with TestClient(app, base_url="http://127.0.0.1") as client:
        assert client.get("/api/v1/health").status_code == 200
        hw = client.get("/api/v1/ai/hardware").json()
        assert hw["ort_available"] is False
        # Core labeling workflows stay 100% operational without AI runtime
        proj = client.post("/api/v1/projects", json={"name": "No AI Needed", "task_type": "object_detection"}, headers=HEADERS)
        assert proj.status_code == 201
        assert client.get("/api/v1/ai/models").status_code == 200

import io
import json
from pathlib import Path
import time
import zipfile

import cv2
from fastapi.testclient import TestClient
import numpy as np

from openlabel.main import create_app
from tests.onnx_helpers import (
    build_constant_classifier_onnx,
    build_constant_mask_onnx,
    build_constant_rtdetr_onnx,
    build_constant_yolo_onnx,
)


HEADERS = {"Origin": "http://127.0.0.1", "X-OpenLabel-Client": "web"}


def _png_bytes(width: int = 128, height: int = 128, color: tuple[int, int, int] = (40, 120, 200)) -> bytes:
    img = np.full((height, width, 3), color, dtype=np.uint8)
    ok, buf = cv2.imencode(".png", img)
    assert ok
    return bytes(buf)


def _wait_job(client: TestClient, job_id: str, timeout: float = 10.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        res = client.get(f"/api/v1/ai/jobs/{job_id}")
        assert res.status_code == 200
        job = res.json()
        if job["status"] in {"completed", "failed", "cancelled"}:
            return job
        time.sleep(0.05)
    raise AssertionError(f"Job {job_id} did not finish in time")


def test_image_object_detection_single_batch_preserves_manual_and_excludes_unapproved_export(tmp_path: Path) -> None:
    app = create_app(tmp_path / "data", models_directory=tmp_path / "models")
    with TestClient(app, base_url="http://127.0.0.1") as client:
        proj = client.post("/api/v1/projects", json={"name": "Det AI", "task_type": "object_detection"}, headers=HEADERS).json()
        pid = proj["id"]
        lbl_person = client.post(f"/api/v1/projects/{pid}/labels", json={"name": "person"}, headers=HEADERS).json()
        lbl_car = client.post(f"/api/v1/projects/{pid}/labels", json={"name": "car"}, headers=HEADERS).json()

        up1 = client.post(
            f"/api/v1/projects/{pid}/assets",
            headers=HEADERS,
            files=[
                ("files", ("a.png", _png_bytes(100, 100, (10, 20, 30)), "image/png")),
                ("files", ("b.png", _png_bytes(100, 100, (60, 70, 80)), "image/png")),
                ("files", ("v.png", _png_bytes(100, 100, (90, 40, 20)), "image/png")),
            ],
        ).json()
        a1, a2, a_val = up1[0]["asset_id"], up1[1]["asset_id"], up1[2]["asset_id"]

        # Add a manual bounding box to a1 (train) and a_val (val)
        manual_save = client.put(
            f"/api/v1/projects/{pid}/assets/{a1}/annotation-set",
            headers=HEADERS,
            json={
                "annotations": [{"id": "manual_box_1", "label_id": lbl_car["id"], "x": 5.0, "y": 5.0, "width": 20.0, "height": 20.0}],
                "status": "labeled",
                "split": "train",
                "base_revision": 0,
            },
        )
        assert manual_save.status_code == 200
        assert client.put(
            f"/api/v1/projects/{pid}/assets/{a_val}/annotation-set",
            headers=HEADERS,
            json={"annotations": [], "status": "negative", "split": "val", "base_revision": 0},
        ).status_code == 200

        # Register custom RT-DETR ONNX detector
        manifest = {
            "schema_version": "1.0",
            "id": "test-rtdetr",
            "name": "Test RT-DETR",
            "version": "1.0.0",
            "task_type": "object_detection",
            "adapter": "rtdetr_det",
            "license": "Apache-2.0",
            "classes": ["person", "car", "dog"],
            "preprocessing": {"input_width": 64, "input_height": 64},
            "postprocessing": {"confidence_threshold": 0.5},
        }
        imp = client.post(
            "/api/v1/ai/models/custom",
            headers=HEADERS,
            data={"manifest": json.dumps(manifest)},
            files={"model_file": ("det.onnx", build_constant_rtdetr_onnx(), "application/octet-stream")},
        )
        assert imp.status_code == 201, imp.text

        # Single prediction on a1
        pred = client.post(
            f"/api/v1/projects/{pid}/ai/predict",
            headers=HEADERS,
            json={"target_type": "asset", "target_id": a1, "model_id": "test-rtdetr", "threshold": 0.5},
        )
        assert pred.status_code == 200, pred.text
        suggestions = pred.json()["suggestions"]
        assert len(suggestions) == 1
        assert suggestions[0]["suggested_label"] == "person"
        assert suggestions[0]["mapped_label_id"] == lbl_person["id"]
        assert suggestions[0]["confidence"] > 0.9

        # Unapproved suggestions MUST NOT appear in export!
        prev = client.get(f"/api/v1/projects/{pid}/exports/preview?format=coco").json()
        exp = client.post(f"/api/v1/projects/{pid}/exports", json={"format": "coco", "token": prev["token"]}, headers=HEADERS)
        assert exp.status_code == 200
        with zipfile.ZipFile(io.BytesIO(exp.content)) as zf:
            train_json = next(name for name in zf.namelist() if name.startswith("annotations/") and "train" in name and name.endswith(".json"))
            coco = json.loads(zf.read(train_json))
            assert len(coco["annotations"]) == 1  # Only the manual box, NOT the pending AI suggestion!

        # Approve suggestion: manual box MUST be preserved alongside the approved AI box!
        app_res = client.post(
            f"/api/v1/projects/{pid}/ai/suggestions/approve",
            headers=HEADERS,
            json={"suggestion_ids": [suggestions[0]["id"]]},
        )
        assert app_res.status_code == 200, app_res.text
        detail = client.get(f"/api/v1/projects/{pid}/assets/{a1}").json()
        assert len(detail["annotations"]) == 2
        assert any(box["id"] == "manual_box_1" for box in detail["annotations"])

        # Batch prediction on pending assets (a2)
        batch_job = client.post(
            f"/api/v1/projects/{pid}/ai/batch",
            headers=HEADERS,
            json={"only_pending": True, "model_id": "test-rtdetr"},
        ).json()
        finished = _wait_job(client, batch_job["id"])
        assert finished["status"] == "completed"
        assert finished["result"]["processed"] == 1
        assert finished["result"]["suggestions_created"] == 1


def test_polygon_segmentation_ai_suggestion_exports_to_yolo_and_coco_seg(tmp_path: Path) -> None:
    app = create_app(tmp_path / "data", models_directory=tmp_path / "models")
    with TestClient(app, base_url="http://127.0.0.1") as client:
        proj = client.post("/api/v1/projects", json={"name": "Seg AI", "task_type": "object_detection"}, headers=HEADERS).json()
        pid = proj["id"]
        lbl = client.post(f"/api/v1/projects/{pid}/labels", json={"name": "leaf"}, headers=HEADERS).json()
        up_seg = client.post(
            f"/api/v1/projects/{pid}/assets",
            headers=HEADERS,
            files=[
                ("files", ("leaf.png", _png_bytes(128, 128, (30, 180, 40)), "image/png")),
                ("files", ("leaf_val.png", _png_bytes(128, 128, (35, 160, 50)), "image/png")),
            ],
        ).json()
        a1, a_val = up_seg[0]["asset_id"], up_seg[1]["asset_id"]
        assert client.put(
            f"/api/v1/projects/{pid}/assets/{a_val}/annotation-set",
            headers=HEADERS,
            json={"annotations": [], "status": "negative", "split": "val", "base_revision": 0},
        ).status_code == 200

        # Register single-session mask segmentation ONNX model
        manifest = {
            "schema_version": "1.0",
            "id": "test-sam",
            "name": "Test SAM",
            "version": "1.0.0",
            "task_type": "polygon_segmentation",
            "adapter": "sam_segment",
            "license": "Apache-2.0",
            "classes": ["leaf"],
            "prompt_modes": ["point", "box"],
            "preprocessing": {"input_width": 32, "input_height": 32},
        }
        imp = client.post(
            "/api/v1/ai/models/custom",
            headers=HEADERS,
            data={"manifest": json.dumps(manifest)},
            files={"model_file": ("sam.onnx", build_constant_mask_onnx(32), "application/octet-stream")},
        )
        assert imp.status_code == 201, imp.text

        pred = client.post(
            f"/api/v1/projects/{pid}/ai/predict",
            headers=HEADERS,
            json={
                "target_type": "asset",
                "target_id": a1,
                "model_id": "test-sam",
                "task_override": "polygon_segmentation",
                "prompt": {"points": [[64, 64]], "point_labels": [1]},
            },
        )
        assert pred.status_code == 200, pred.text
        sugs = pred.json()["suggestions"]
        assert len(sugs) == 1
        pts = sugs[0]["payload"]["points"]
        assert len(pts) >= 3

        # Approve polygon suggestion
        appr = client.post(
            f"/api/v1/projects/{pid}/ai/suggestions/approve",
            headers=HEADERS,
            json={"suggestion_ids": [sugs[0]["id"]], "label_override_id": lbl["id"]},
        )
        assert appr.status_code == 200, appr.text

        # Assign split=train and export YOLO Segmentation & COCO Segmentation
        detail = client.get(f"/api/v1/projects/{pid}/assets/{a1}").json()
        assert len(detail["annotations"]) == 1
        assert len(detail["annotations"][0]["points"]) >= 3
        client.put(
            f"/api/v1/projects/{pid}/assets/{a1}/annotation-set",
            headers=HEADERS,
            json={
                "annotations": detail["annotations"],
                "status": "labeled",
                "split": "train",
                "base_revision": detail["revision"],
            },
        )
        for fmt in ("yolo_seg", "coco_seg"):
            prev = client.get(f"/api/v1/projects/{pid}/exports/preview?format={fmt}").json()
            exp = client.post(f"/api/v1/projects/{pid}/exports", json={"format": fmt, "token": prev["token"]}, headers=HEADERS)
            assert exp.status_code == 200
            with zipfile.ZipFile(io.BytesIO(exp.content)) as zf:
                assert zf.namelist()


def test_image_classification_single_and_batch(tmp_path: Path) -> None:
    app = create_app(tmp_path / "data", models_directory=tmp_path / "models")
    with TestClient(app, base_url="http://127.0.0.1") as client:
        proj = client.post("/api/v1/projects", json={"name": "Cls AI", "task_type": "image_classification"}, headers=HEADERS).json()
        pid = proj["id"]
        client.post(f"/api/v1/projects/{pid}/labels", json={"name": "cat"}, headers=HEADERS)
        lbl_dog = client.post(f"/api/v1/projects/{pid}/labels", json={"name": "dog"}, headers=HEADERS).json()
        a1 = client.post(
            f"/api/v1/projects/{pid}/assets",
            headers=HEADERS,
            files=[("files", ("pet.png", _png_bytes(64, 64), "image/png"))],
        ).json()[0]["asset_id"]

        manifest = {
            "schema_version": "1.0",
            "id": "test-mobilenet",
            "name": "Test MobileNetV3",
            "version": "1.0.0",
            "task_type": "image_classification",
            "adapter": "image_classifier",
            "license": "Apache-2.0",
            "classes": ["cat", "dog", "bird"],
            "preprocessing": {"input_width": 32, "input_height": 32},
        }
        imp = client.post(
            "/api/v1/ai/models/custom",
            headers=HEADERS,
            data={"manifest": json.dumps(manifest)},
            files={"model_file": ("cls.onnx", build_constant_classifier_onnx((0.1, 4.0, -0.5), size=32), "application/octet-stream")},
        )
        assert imp.status_code == 201, imp.text

        pred = client.post(
            f"/api/v1/projects/{pid}/ai/predict",
            headers=HEADERS,
            json={"target_type": "asset", "target_id": a1, "model_id": "test-mobilenet"},
        )
        assert pred.status_code == 200
        sugs = pred.json()["suggestions"]
        assert sugs[0]["suggested_label"] == "dog"
        assert sugs[0]["mapped_label_id"] == lbl_dog["id"]

        appr = client.post(
            f"/api/v1/projects/{pid}/ai/suggestions/approve",
            headers=HEADERS,
            json={"suggestion_ids": [sugs[0]["id"]]},
        )
        assert appr.status_code == 200
        detail = client.get(f"/api/v1/projects/{pid}/assets/{a1}").json()
        assert detail["classification_label_id"] == lbl_dog["id"]
        assert detail["status"] == "labeled"

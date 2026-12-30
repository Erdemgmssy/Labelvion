"""Regression tests for all 5 findings from INDEPENDENT_AUDIT_SKYDIVE.md."""
from hashlib import sha256
import io
import json
from pathlib import Path
import threading
import time

import cv2
from fastapi.testclient import TestClient
import numpy as np

from labelvion.ai import suggestions as suggestions_mod
from labelvion.ai.adapters import PredictionItem
from labelvion.ai.manager import _is_allowed_download_url
from labelvion.ai.manifest import ModelFileSpec, ModelManifest
from labelvion.ai.suggestions import approve_suggestions, reject_suggestions, store_suggestions
from labelvion.api.errors import ApiError
from labelvion.main import create_app
from labelvion.storage.database import write_transaction
from tests.onnx_helpers import build_constant_classifier_onnx


HEADERS = {"Origin": "http://127.0.0.1", "X-Labelvion-Client": "web"}


def _png_bytes() -> bytes:
    img = np.full((120, 120, 3), (60, 110, 150), dtype=np.uint8)
    ok, buf = cv2.imencode(".png", img)
    assert ok
    return bytes(buf)


class _FakeHttpResponse(io.BytesIO):
    def __init__(self, data: bytes, url: str = "https://huggingface.co/test/model.onnx", delay: float = 0.0) -> None:
        super().__init__(data)
        self._url = url
        self._delay = delay

    def geturl(self) -> str:
        return self._url

    def read(self, size: int = -1) -> bytes:
        if self._delay > 0:
            time.sleep(self._delay)
        return super().read(size)

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()


def test_atomic_approval_rolls_back_on_failure_and_prevents_reject_overwrite(tmp_path: Path, monkeypatch) -> None:
    data_dir = tmp_path / "data"
    db_path = data_dir / "openlabel.sqlite3"
    app = create_app(data_dir, models_directory=tmp_path / "models")
    with TestClient(app, base_url="http://127.0.0.1") as client:
        proj = client.post("/api/v1/projects", json={"name": "AtomicAI", "task_type": "object_detection"}, headers=HEADERS).json()
        pid = proj["id"]
        lbl = client.post(f"/api/v1/projects/{pid}/labels", json={"name": "car"}, headers=HEADERS).json()
        aid = client.post(
            f"/api/v1/projects/{pid}/assets",
            headers=HEADERS,
            files=[("files", ("a.png", _png_bytes(), "image/png"))],
        ).json()[0]["asset_id"]

        sugs = store_suggestions(
            db_path, pid, "asset", aid, 0,
            [
                PredictionItem("object_detection", "car", 0.9, {"x": 10.0, "y": 10.0, "width": 20.0, "height": 20.0}, "m", "1.0"),
                PredictionItem("object_detection", "car", 0.8, {"x": 40.0, "y": 40.0, "width": 25.0, "height": 25.0}, "m", "1.0"),
            ],
        )
        s1, s2 = sugs[0]["id"], sugs[1]["id"]

        # 1. Fault injection right after annotation insert inside approve_suggestions:
        #    Both annotation write AND suggestion status update MUST roll back atomically!
        orig_apply = suggestions_mod.apply_annotation_set

        def apply_then_crash(conn, project_id, asset_id, data):
            orig_apply(conn, project_id, asset_id, data)
            raise RuntimeError("Simulated crash before commit")

        monkeypatch.setattr(suggestions_mod, "apply_annotation_set", apply_then_crash)
        try:
            approve_suggestions(db_path, pid, [s1])
            assert False, "Expected simulated crash"
        except RuntimeError as exc:
            assert "Simulated crash" in str(exc)

        monkeypatch.setattr(suggestions_mod, "apply_annotation_set", orig_apply)
        detail = client.get(f"/api/v1/projects/{pid}/assets/{aid}").json()
        assert detail["revision"] == 0
        assert detail["annotations"] == []
        assert detail["status"] == "pending"
        all_pending = client.get(f"/api/v1/projects/{pid}/ai/suggestions?status=pending").json()
        assert {s["id"] for s in all_pending} == {s1, s2}

        # 2. Mixed batch (one rejected, one pending) must fail with 409 without applying the pending one
        assert reject_suggestions(db_path, pid, [s2])["rejected"] == 1
        mixed = client.post(
            f"/api/v1/projects/{pid}/ai/suggestions/approve",
            headers=HEADERS,
            json={"suggestion_ids": [s1, s2]},
        )
        assert mixed.status_code == 409
        assert mixed.json()["code"] == "suggestion_already_resolved"
        assert client.get(f"/api/v1/projects/{pid}/assets/{aid}").json()["annotations"] == []

        # 3. Concurrent approve vs reject on s1: strictly serialized, consistent final state
        outcomes: list[tuple[str, str]] = []
        barrier = threading.Barrier(2)

        def do_approve():
            barrier.wait()
            try:
                approve_suggestions(db_path, pid, [s1])
                outcomes.append(("approve", "ok"))
            except ApiError as err:
                outcomes.append(("approve", err.code))

        def do_reject():
            barrier.wait()
            res = reject_suggestions(db_path, pid, [s1])
            outcomes.append(("reject", f"count={res['rejected']}"))

        t1 = threading.Thread(target=do_approve)
        t2 = threading.Thread(target=do_reject)
        t1.start()
        t2.start()
        t1.join()
        t2.join()

        final_asset = client.get(f"/api/v1/projects/{pid}/assets/{aid}").json()
        final_sug = [s for s in client.get(f"/api/v1/projects/{pid}/ai/suggestions?status=all").json() if s["id"] == s1][0]
        if final_sug["status"] == "approved":
            assert len(final_asset["annotations"]) == 1
            assert ("reject", "count=0") in outcomes
        else:
            assert final_sug["status"] == "rejected"
            assert len(final_asset["annotations"]) == 0
            assert ("approve", "suggestion_already_resolved") in outcomes


def test_production_ssrf_blocks_loopback_http_and_private_ips(tmp_path: Path) -> None:
    allowed = [
        "https://huggingface.co/onnx-community/rtdetr_r18vd/resolve/main/config.json",
        "https://cdn-lfs.huggingface.co/repos/abc",
        "https://cas-bridge.xethub.hf.co/xet-bridge-us/123",
    ]
    blocked = [
        "http://huggingface.co/file.onnx",
        "http://127.0.0.1:8000/api/v1/health",
        "https://127.0.0.1/model.onnx",
        "http://localhost:8000/model.onnx",
        "https://localhost/model.onnx",
        "https://[::1]/model.onnx",
        "https://169.254.169.254/latest/meta-data/",
        "https://10.0.0.1/model.onnx",
        "https://192.168.1.1/model.onnx",
        "https://user:pass@huggingface.co/model.onnx",
        "https://evil-huggingface.co/model.onnx",
        "https://huggingface.co.evil.com/model.onnx",
    ]
    for url in allowed:
        assert _is_allowed_download_url(url), f"Expected allowed: {url}"
    for url in blocked:
        assert not _is_allowed_download_url(url), f"Expected blocked: {url}"

    app = create_app(tmp_path / "data", models_directory=tmp_path / "models")
    with TestClient(app, base_url="http://127.0.0.1"):
        manager = app.state.ai_services["manager"]
        manifest = ModelManifest(
            id="loopback-denied",
            name="Loopback Denied",
            version="1.0.0",
            task_type="image_classification",
            adapter="image_classifier",
            license="MIT",
            source="https://huggingface.co",
            files=[
                ModelFileSpec(
                    filename="model.onnx",
                    role="model",
                    url="http://127.0.0.1:8000/secret.onnx",
                    size_bytes=128,
                    sha256="a" * 64,
                )
            ],
        )
        try:
            manager.download_catalog_model("loopback-denied", confirmed=True, catalog_override=manifest)
            assert False, "Production download MUST reject loopback URLs"
        except ApiError as err:
            assert err.status == 400
            assert err.code == "disallowed_model_url"


def test_concurrent_downloads_locked_and_failed_upgrade_preserves_existing_model(tmp_path: Path, monkeypatch) -> None:
    app = create_app(tmp_path / "data", models_directory=tmp_path / "models")
    payload_v1 = build_constant_classifier_onnx(size=32)
    digest_v1 = sha256(payload_v1).hexdigest()
    with TestClient(app, base_url="http://127.0.0.1"):
        manager = app.state.ai_services["manager"]
        manifest_v1 = ModelManifest(
            id="safe-dl-model",
            name="Safe DL Model",
            version="1.0.0",
            task_type="image_classification",
            adapter="image_classifier",
            license="MIT",
            source="https://huggingface.co",
            files=[
                ModelFileSpec(
                    filename="model.onnx",
                    role="model",
                    url="https://huggingface.co/test/model.onnx",
                    size_bytes=len(payload_v1),
                    sha256=digest_v1,
                )
            ],
        )
        # 1. Install v1 cleanly via injected test transport
        installed = manager.download_catalog_model(
            "safe-dl-model",
            confirmed=True,
            catalog_override=manifest_v1,
            transport_open=lambda _req: _FakeHttpResponse(payload_v1),
        )
        assert installed["installed"] is True
        model_file = tmp_path / "models" / "safe-dl-model" / "model.onnx"
        assert model_file.read_bytes() == payload_v1

        # 2. Concurrent download for the SAME model_id: second call MUST fail fast with 409
        started = threading.Event()
        release = threading.Event()
        second_error: list[str] = []

        def slow_transport(_req):
            started.set()
            release.wait(timeout=5.0)
            return _FakeHttpResponse(payload_v1)

        t1 = threading.Thread(
            target=lambda: manager.download_catalog_model(
                "safe-dl-model",
                confirmed=True,
                catalog_override=manifest_v1,
                transport_open=slow_transport,
            )
        )
        t1.start()
        assert started.wait(timeout=2.0)
        try:
            manager.download_catalog_model(
                "safe-dl-model",
                confirmed=True,
                catalog_override=manifest_v1,
                transport_open=lambda _req: _FakeHttpResponse(payload_v1),
            )
        except ApiError as err:
            second_error.append(err.code)
        finally:
            release.set()
            t1.join()
        assert second_error == ["model_operation_in_progress"]

        # 3. Failed DB upsert during upgrade MUST roll back and keep v1 files intact!
        payload_v2 = build_constant_classifier_onnx(logits=(1.0, 2.0, 3.0), size=32)
        manifest_v2 = manifest_v1.model_copy(
            update={
                "version": "2.0.0",
                "files": [
                    ModelFileSpec(
                        filename="model.onnx",
                        role="model",
                        url="https://huggingface.co/test/model_v2.onnx",
                        size_bytes=len(payload_v2),
                        sha256=sha256(payload_v2).hexdigest(),
                    )
                ],
            }
        )
        orig_upsert = manager._upsert_installed_model

        def failing_upsert(*_args, **_kwargs):
            raise RuntimeError("Simulated DB failure during upgrade")

        monkeypatch.setattr(manager, "_upsert_installed_model", failing_upsert)
        try:
            manager.download_catalog_model(
                "safe-dl-model",
                confirmed=True,
                catalog_override=manifest_v2,
                transport_open=lambda _req: _FakeHttpResponse(payload_v2),
            )
            assert False, "Expected failing_upsert"
        except RuntimeError:
            pass
        monkeypatch.setattr(manager, "_upsert_installed_model", orig_upsert)
        assert model_file.read_bytes() == payload_v1
        assert manager.get_model("safe-dl-model")["version"] == "1.0.0"
        assert not list((tmp_path / "models").glob(".staging-*"))
        assert not list((tmp_path / "models").glob(".backup-*"))


def test_suggestion_payload_strict_validation_returns_422_never_500(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    db_path = data_dir / "openlabel.sqlite3"
    app = create_app(data_dir, models_directory=tmp_path / "models")
    with TestClient(app, base_url="http://127.0.0.1") as client:
        proj = client.post("/api/v1/projects", json={"name": "StrictPoly", "task_type": "object_detection"}, headers=HEADERS).json()
        pid = proj["id"]
        lbl = client.post(f"/api/v1/projects/{pid}/labels", json={"name": "obj"}, headers=HEADERS).json()
        aid = client.post(
            f"/api/v1/projects/{pid}/assets",
            headers=HEADERS,
            files=[("files", ("p.png", _png_bytes(), "image/png"))],
        ).json()[0]["asset_id"]

        poly_sug = store_suggestions(
            db_path, pid, "asset", aid, 0,
            [
                PredictionItem(
                    "polygon_segmentation",
                    "obj",
                    0.9,
                    {"x": 10.0, "y": 10.0, "width": 30.0, "height": 30.0, "points": [[10.0, 10.0], [40.0, 10.0], [40.0, 40.0]]},
                    "sam",
                    "1.0",
                )
            ],
        )[0]
        box_sug = store_suggestions(
            db_path, pid, "asset", aid, 0,
            [PredictionItem("object_detection", "obj", 0.9, {"x": 5.0, "y": 5.0, "width": 20.0, "height": 20.0}, "det", "1.0")],
            replace_pending=False,
        )[0]

        # Empty dict, box-only, collinear, out-of-bounds, bool coords MUST all return 422 on PATCH!
        for bad_poly in [
            {},
            {"x": 10, "y": 10, "width": 20, "height": 20},
            {"points": [[0, 0], [10, 10]]},
            {"points": [[0, 0], [10, 10], [20, 20]]},
            {"points": [[0, 0], [200, 0], [0, 50]]},
            {"points": [[True, 0], [10, 0], [0, 10]]},
        ]:
            r = client.patch(
                f"/api/v1/projects/{pid}/ai/suggestions/{poly_sug['id']}",
                headers=HEADERS,
                json={"payload": bad_poly},
            )
            assert r.status_code == 422, f"Expected 422 for polygon payload {bad_poly}, got {r.status_code}"

        for bad_box in [
            {},
            {"x": 10, "y": 10, "width": 20},
            {"x": True, "y": 10, "width": 20, "height": 20},
            {"x": -1, "y": 10, "width": 20, "height": 20},
            {"x": 10, "y": 10, "width": 0, "height": 20},
        ]:
            r = client.patch(
                f"/api/v1/projects/{pid}/ai/suggestions/{box_sug['id']}",
                headers=HEADERS,
                json={"payload": bad_box},
            )
            assert r.status_code == 422, f"Expected 422 for box payload {bad_box}, got {r.status_code}"

        # Even if a corrupt empty payload somehow exists in DB, POST /approve MUST return 422 (NOT 500)!
        with write_transaction(db_path) as conn:
            conn.execute("UPDATE ai_suggestions SET payload_json = '{}' WHERE id = ?", (poly_sug["id"],))
        appr_bad = client.post(
            f"/api/v1/projects/{pid}/ai/suggestions/approve",
            headers=HEADERS,
            json={"suggestion_ids": [poly_sug["id"]], "label_override_id": lbl["id"]},
        )
        assert appr_bad.status_code == 422
        assert appr_bad.json()["code"] == "invalid_annotation_set"

"""Pre-release audit regression tests: redirect SSRF, download limits, payload bounds, SAM 2.1 named outputs."""
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import threading
from types import SimpleNamespace

import cv2
from fastapi.testclient import TestClient
import numpy as np

from openlabel.ai.adapters import PredictionItem
from openlabel.ai.adapters.vision import SamSegmentationAdapter
from openlabel.ai.manager import _SafeRedirectHandler
from openlabel.ai.manifest import ModelFileSpec, ModelManifest
from openlabel.ai.runtime import LoadedModelBundle
from openlabel.ai.suggestions import store_suggestions
from openlabel.main import create_app
from urllib.request import build_opener


HEADERS = {"Origin": "http://127.0.0.1", "X-OpenLabel-Client": "web"}


def _start_custom_server(handler_cls) -> tuple[HTTPServer, int]:
    server = HTTPServer(("127.0.0.1", 0), handler_cls)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, port


def test_download_blocks_disallowed_redirect_and_oversized_payload(tmp_path: Path) -> None:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            if self.path == "/redirect-evil":
                self.send_response(302)
                self.send_header("Location", "https://evil.example.invalid/malware.onnx")
                self.end_headers()
                return
            if self.path == "/oversized":
                payload = b"A" * (2 * 1024 * 1024)
                self.send_response(200)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                return
            self.send_response(404)
            self.end_headers()

        def log_message(self, _fmt, *_args):
            return

    server, port = _start_custom_server(Handler)
    app = create_app(tmp_path / "data", models_directory=tmp_path / "models")
    try:
        with TestClient(app, base_url="http://127.0.0.1"):
            manager = app.state.ai_services["manager"]

            # 1. Redirect to disallowed host must be blocked by production _SafeRedirectHandler (SSRF protection)
            redirect_manifest = ModelManifest(
                id="ssrf-test",
                name="SSRF Test",
                version="1.0.0",
                task_type="image_classification",
                adapter="image_classifier",
                license="MIT",
                source="https://huggingface.co",
                files=[
                    ModelFileSpec(
                        filename="model.onnx",
                        role="model",
                        url=f"http://127.0.0.1:{port}/redirect-evil",
                        size_bytes=128,
                        sha256="a" * 64,
                    )
                ],
            )
            test_opener = build_opener(_SafeRedirectHandler())
            try:
                manager.download_catalog_model(
                    "ssrf-test",
                    confirmed=True,
                    catalog_override=redirect_manifest,
                    transport_open=lambda req: test_opener.open(req, timeout=10),
                )
                assert False, "Expected disallowed_model_url"
            except Exception as exc:
                assert getattr(exc, "code", None) == "disallowed_model_url"

            # 2. Oversized stream beyond manifest size_bytes + 1 MiB must be aborted & cleaned up
            oversized_manifest = ModelManifest(
                id="oversized-test",
                name="Oversized Test",
                version="1.0.0",
                task_type="image_classification",
                adapter="image_classifier",
                license="MIT",
                source="https://huggingface.co",
                files=[
                    ModelFileSpec(
                        filename="model.onnx",
                        role="model",
                        url=f"http://127.0.0.1:{port}/oversized",
                        size_bytes=100,
                        sha256=sha256(b"A" * 100).hexdigest(),
                    )
                ],
            )
            try:
                manager.download_catalog_model(
                    "oversized-test",
                    confirmed=True,
                    catalog_override=oversized_manifest,
                    transport_open=lambda req: test_opener.open(req, timeout=10),
                )
                assert False, "Expected model_download_size_exceeded"
            except Exception as exc:
                assert getattr(exc, "code", None) == "model_download_size_exceeded"
            assert not list((tmp_path / "models").glob(".staging-oversized-test*"))

            # 3. Unreachable port returns clean model_download_network_error
            offline_manifest = ModelManifest(
                id="offline-test",
                name="Offline Test",
                version="1.0.0",
                task_type="image_classification",
                adapter="image_classifier",
                license="MIT",
                source="https://huggingface.co",
                files=[
                    ModelFileSpec(
                        filename="model.onnx",
                        role="model",
                        url="http://127.0.0.1:1/unreachable.onnx",
                        size_bytes=100,
                        sha256="b" * 64,
                    )
                ],
            )
            try:
                manager.download_catalog_model(
                    "offline-test",
                    confirmed=True,
                    catalog_override=offline_manifest,
                    transport_open=lambda req: test_opener.open(req, timeout=10),
                )
                assert False, "Expected model_download_network_error"
            except Exception as exc:
                assert getattr(exc, "code", None) == "model_download_network_error"
    finally:
        server.shutdown()


def test_suggestion_edit_payload_bounds_enforced(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    db_path = data_dir / "openlabel.sqlite3"
    app = create_app(data_dir, models_directory=tmp_path / "models")
    with TestClient(app, base_url="http://127.0.0.1") as client:
        # Image detection out-of-bounds edit rejected
        proj = client.post("/api/v1/projects", json={"name": "BoundsDet", "task_type": "object_detection"}, headers=HEADERS).json()
        pid = proj["id"]
        img = np.zeros((100, 100, 3), dtype=np.uint8)
        ok, buf = cv2.imencode(".png", img)
        assert ok
        aid = client.post(
            f"/api/v1/projects/{pid}/assets",
            headers=HEADERS,
            files=[("files", ("sq.png", bytes(buf), "image/png"))],
        ).json()[0]["asset_id"]
        sug = store_suggestions(
            db_path, pid, "asset", aid, 0,
            [PredictionItem("object_detection", "car", 0.9, {"x": 10.0, "y": 10.0, "width": 20.0, "height": 20.0}, "m", "1.0")],
        )[0]
        bad_box = client.patch(
            f"/api/v1/projects/{pid}/ai/suggestions/{sug['id']}",
            headers=HEADERS,
            json={"payload": {"x": 90.0, "y": 10.0, "width": 50.0, "height": 20.0}},
        )
        assert bad_box.status_code == 422
        assert bad_box.json()["code"] == "box_out_of_bounds"

        # Text span out-of-bounds edit rejected
        tproj = client.post("/api/v1/projects", json={"name": "BoundsNer", "task_type": "span_annotation"}, headers=HEADERS).json()
        tpid = tproj["id"]
        client.post(
            f"/api/v1/projects/{tpid}/texts",
            headers=HEADERS,
            files=[("files", ("s.txt", "Merhaba dünya".encode("utf-8"), "text/plain"))],
        )
        tid = client.get(f"/api/v1/projects/{tpid}/texts").json()["items"][0]["id"]
        tsug = store_suggestions(
            db_path, tpid, "text", tid, 0,
            [PredictionItem("span_annotation", "LOC", 0.9, {"start": 0, "end": 7, "text": "Merhaba"}, "m", "1.0")],
        )[0]
        bad_span = client.patch(
            f"/api/v1/projects/{tpid}/ai/suggestions/{tsug['id']}",
            headers=HEADERS,
            json={"payload": {"start": 0, "end": 999}},
        )
        assert bad_span.status_code == 422
        assert bad_span.json()["code"] == "span_out_of_bounds"


def test_sam21_decoder_reads_outputs_by_name_not_position() -> None:
    """Regression: onnx-community SAM 2.1 outputs [iou_scores, pred_masks, object_score_logits]."""
    class FakeEncoder:
        def get_inputs(self):
            return [SimpleNamespace(name="pixel_values")]

        def get_outputs(self):
            return [SimpleNamespace(name="image_embeddings.0")]

        def run(self, _out, _feed):
            return [np.zeros((1, 32, 8, 8), dtype=np.float32)]

    class FakeDecoder:
        def get_inputs(self):
            return [
                SimpleNamespace(name="input_points"),
                SimpleNamespace(name="input_labels"),
                SimpleNamespace(name="input_boxes"),
                SimpleNamespace(name="image_embeddings.0"),
            ]

        def get_outputs(self):
            return [
                SimpleNamespace(name="iou_scores"),
                SimpleNamespace(name="pred_masks"),
                SimpleNamespace(name="object_score_logits"),
            ]

        def run(self, _out, _feed):
            ious = np.array([[[0.2, 0.95, 0.4]]], dtype=np.float32)
            masks = np.full((1, 1, 3, 64, 64), -5.0, dtype=np.float32)
            masks[0, 0, 1, 16:48, 16:48] = 5.0  # Best mask (index 1) is centered square
            obj = np.array([[[2.0]]], dtype=np.float32)
            return [ious, masks, obj]

    manifest = ModelManifest(
        id="sam21-regression",
        name="SAM21 Regression",
        version="2.1.0",
        task_type="polygon_segmentation",
        adapter="sam_segment",
        license="Apache-2.0",
        source="local",
        classes=["object"],
        preprocessing={"input_width": 64, "input_height": 64, "extra": {"sam_variant": "sam21"}},
    )
    bundle = LoadedModelBundle(
        model_id="sam21-regression",
        sessions={"encoder": FakeEncoder(), "decoder": FakeDecoder()},
        tokenizer=None,
        config={},
        provider="CPUExecutionProvider",
        device="cpu",
        fallback_to_cpu=False,
    )
    adapter = SamSegmentationAdapter()
    img = np.zeros((128, 128, 3), dtype=np.uint8)
    preds = adapter.predict_image(manifest, bundle, img, threshold=0.5, prompt={"points": [[64, 64]], "point_labels": [1]})
    assert len(preds) == 1
    assert abs(preds[0].confidence - 0.95) < 0.01
    # Must segment the centered square (~[32..96]), NOT the full image!
    assert 20.0 <= preds[0].payload["x"] <= 40.0
    assert 45.0 <= preds[0].payload["width"] <= 80.0

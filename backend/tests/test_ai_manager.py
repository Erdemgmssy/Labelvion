from hashlib import sha256
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import threading
import time

from fastapi.testclient import TestClient

from openlabel.ai.manifest import ModelFileSpec, ModelManifest
from openlabel.main import create_app
from tests.onnx_helpers import build_constant_classifier_onnx


HEADERS = {"Origin": "http://127.0.0.1", "X-OpenLabel-Client": "web"}


def _start_local_file_server(files: dict[str, bytes], *, delay_per_chunk: float = 0.0) -> tuple[HTTPServer, int]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            payload = files.get(self.path)
            if payload is None:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            step = 1024
            for idx in range(0, len(payload), step):
                if delay_per_chunk > 0:
                    time.sleep(delay_per_chunk)
                try:
                    self.wfile.write(payload[idx : idx + step])
                    self.wfile.flush()
                except OSError:
                    break

        def log_message(self, _format, *_args):
            return

    server = HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, port


def test_download_requires_confirmation_verifies_sha256_and_lifecycle(tmp_path: Path) -> None:
    onnx_bytes = build_constant_classifier_onnx()
    digest = sha256(onnx_bytes).hexdigest()
    server, port = _start_local_file_server({"/model.onnx": onnx_bytes})
    app = create_app(tmp_path / "data", models_directory=tmp_path / "models")
    try:
        with TestClient(app, base_url="http://127.0.0.1") as client:
            # Missing confirmation rejected
            res = client.post("/api/v1/ai/models/mobilenetv3-small-in1k/download", json={"confirmed": False}, headers=HEADERS)
            assert res.status_code == 400
            assert res.json()["code"] == "download_confirmation_required"

            # Direct catalog download with SHA-256 verification via local server
            manager = app.state.ai_services["manager"]
            override = ModelManifest(
                id="local-test-cls",
                name="Local Test Classifier",
                version="1.0.0",
                task_type="image_classification",
                adapter="image_classifier",
                license="MIT",
                source="http://127.0.0.1",
                classes=["cat", "dog", "bird"],
                files=[
                    ModelFileSpec(
                        filename="model.onnx",
                        role="model",
                        url=f"http://127.0.0.1:{port}/model.onnx",
                        size_bytes=len(onnx_bytes),
                        sha256=digest,
                    )
                ],
            )
            installed = manager.download_catalog_model(
                "local-test-cls",
                confirmed=True,
                catalog_override=override,
                transport_open=lambda req: __import__("urllib.request").request.urlopen(req, timeout=10),
            )
            assert installed["installed"] is True
            assert installed["enabled"] is True
            assert installed["is_default"] is True
            assert (tmp_path / "models" / "local-test-cls" / "model.onnx").is_file()

            # Enable / disable / default / manifest export / delete via HTTP API
            dis = client.post("/api/v1/ai/models/local-test-cls/disable", headers=HEADERS)
            assert dis.status_code == 200 and dis.json()["enabled"] is False
            en = client.post("/api/v1/ai/models/local-test-cls/enable", headers=HEADERS)
            assert en.status_code == 200 and en.json()["enabled"] is True
            df = client.post("/api/v1/ai/models/local-test-cls/default", headers=HEADERS)
            assert df.status_code == 200 and df.json()["is_default"] is True
            manifest_res = client.get("/api/v1/ai/models/local-test-cls/manifest")
            assert manifest_res.status_code == 200
            assert manifest_res.json()["schema_version"] == "1.0"
            deleted = client.delete("/api/v1/ai/models/local-test-cls", headers=HEADERS)
            assert deleted.status_code == 200
            assert not (tmp_path / "models" / "local-test-cls").exists()
    finally:
        server.shutdown()


def test_download_sha256_mismatch_discards_corrupt_files(tmp_path: Path) -> None:
    onnx_bytes = build_constant_classifier_onnx()
    server, port = _start_local_file_server({"/model.onnx": onnx_bytes})
    app = create_app(tmp_path / "data", models_directory=tmp_path / "models")
    try:
        with TestClient(app, base_url="http://127.0.0.1"):
            manager = app.state.ai_services["manager"]
            bad_override = ModelManifest(
                id="corrupt-test",
                name="Corrupt Test",
                version="1.0.0",
                task_type="image_classification",
                adapter="image_classifier",
                license="MIT",
                source="http://127.0.0.1",
                files=[
                    ModelFileSpec(
                        filename="model.onnx",
                        role="model",
                        url=f"http://127.0.0.1:{port}/model.onnx",
                        size_bytes=len(onnx_bytes),
                        sha256="0" * 64,
                    )
                ],
            )
            try:
                manager.download_catalog_model(
                    "corrupt-test",
                    confirmed=True,
                    catalog_override=bad_override,
                    transport_open=lambda req: __import__("urllib.request").request.urlopen(req, timeout=10),
                )
                assert False, "Expected checksum mismatch ApiError"
            except Exception as exc:
                assert getattr(exc, "code", None) == "model_checksum_mismatch"
            assert not (tmp_path / "models" / "corrupt-test").exists()
            assert not (tmp_path / "models" / ".staging-corrupt-test").exists()
    finally:
        server.shutdown()


def test_download_cancellation_cleans_up_staging(tmp_path: Path) -> None:
    payload = b"x" * 16_384
    server, port = _start_local_file_server({"/big.onnx": payload}, delay_per_chunk=0.02)
    app = create_app(tmp_path / "data", models_directory=tmp_path / "models")
    try:
        with TestClient(app, base_url="http://127.0.0.1"):
            manager = app.state.ai_services["manager"]
            cancel = threading.Event()
            override = ModelManifest(
                id="cancel-test",
                name="Cancel Test",
                version="1.0.0",
                task_type="image_classification",
                adapter="image_classifier",
                license="MIT",
                source="http://127.0.0.1",
                files=[
                    ModelFileSpec(
                        filename="big.onnx",
                        role="model",
                        url=f"http://127.0.0.1:{port}/big.onnx",
                        size_bytes=len(payload),
                        sha256=sha256(payload).hexdigest(),
                    )
                ],
            )
            cancel.set()
            try:
                manager.download_catalog_model(
                    "cancel-test",
                    confirmed=True,
                    cancel_event=cancel,
                    catalog_override=override,
                    transport_open=lambda req: __import__("urllib.request").request.urlopen(req, timeout=10),
                )
                assert False, "Expected download_cancelled"
            except RuntimeError as exc:
                assert str(exc) == "download_cancelled"
            assert not (tmp_path / "models" / "cancel-test").exists()
            assert not (tmp_path / "models" / ".staging-cancel-test").exists()
    finally:
        server.shutdown()

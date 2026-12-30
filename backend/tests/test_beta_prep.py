"""Regression tests for v1.0.0-beta.1 TLS download error handling."""

from __future__ import annotations

import ssl
from urllib.error import URLError

import pytest

from labelvion.ai.manifest import ModelFileSpec, ModelManifest
from labelvion.api.errors import ApiError
from labelvion.main import create_app


def _dummy_manifest() -> ModelManifest:
    return ModelManifest(
        id="tls-test-model",
        name="TLS Test Model",
        version="1.0.0",
        description_en="Synthetic manifest for TLS error handling test.",
        description_tr="TLS hata yönetimi testi için sentetik manifest.",
        task_type="image_classification",
        adapter="image_classification",
        license="Apache-2.0",
        source="https://huggingface.co/example/tls-test",
        files=[
            ModelFileSpec(
                filename="model.onnx",
                role="model",
                url="https://huggingface.co/example/tls-test/resolve/main/model.onnx",
                size_bytes=100,
                sha256="0" * 64,
            )
        ],
    )


def test_model_download_tls_error_reports_distinct_503_without_disabling_tls(tmp_path):
    app = create_app(tmp_path / "data", models_directory=tmp_path / "models")
    manager = app.state.ai_services["manager"]

    def failing_transport(_req):
        raise URLError(ssl.SSLCertVerificationError("certificate verify failed"))

    with pytest.raises(ApiError) as exc_info:
        manager.download_catalog_model(
            "tls-test-model",
            confirmed=True,
            catalog_override=_dummy_manifest(),
            transport_open=failing_transport,
        )

    assert exc_info.value.status == 503
    assert exc_info.value.code == "model_download_tls_error"
    assert not (tmp_path / "models" / "tls-test-model").exists()

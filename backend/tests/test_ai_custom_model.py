import json
from pathlib import Path

from fastapi.testclient import TestClient

from labelvion.main import create_app
from tests.onnx_helpers import (
    build_constant_classifier_onnx,
    build_constant_ner_onnx,
    build_constant_yolo_onnx,
    build_custom_domain_onnx,
    build_malicious_external_data_onnx,
    build_minimal_wordlevel_tokenizer_json,
)


HEADERS = {"Origin": "http://127.0.0.1", "X-Labelvion-Client": "web"}


def test_import_valid_custom_onnx_models_and_test_inference(tmp_path: Path) -> None:
    app = create_app(tmp_path / "data", models_directory=tmp_path / "models")
    with TestClient(app, base_url="http://127.0.0.1") as client:
        # 1. Valid custom image classifier ONNX
        manifest_cls = {
            "schema_version": "1.0",
            "id": "custom-cls-v1",
            "name": "Custom Fruit Classifier",
            "version": "1.0.0",
            "task_type": "image_classification",
            "adapter": "image_classifier",
            "license": "MIT",
            "classes": ["apple", "banana", "cherry"],
            "preprocessing": {"input_width": 32, "input_height": 32, "input_dtype": "float32"},
        }
        res = client.post(
            "/api/v1/ai/models/custom",
            headers=HEADERS,
            data={"manifest": json.dumps(manifest_cls)},
            files={"model_file": ("fruit.onnx", build_constant_classifier_onnx(size=32), "application/octet-stream")},
        )
        assert res.status_code == 201, res.text
        body = res.json()
        assert body["model"]["source"] == "custom"
        assert body["model"]["installed"] is True
        assert body["validation"]["valid"] is True
        assert body["validation"]["inputs"][0]["name"] == "pixel_values"
        assert body["validation"]["latency_ms"] >= 0

        # 2. Valid custom YOLO ONNX
        manifest_yolo = {
            "schema_version": "1.0",
            "id": "custom-yolo-v1",
            "name": "Custom YOLOX",
            "version": "1.0.0",
            "task_type": "object_detection",
            "adapter": "yolo_det",
            "license": "Apache-2.0",
            "classes": ["helmet", "vest"],
            "preprocessing": {"input_width": 64, "input_height": 64},
            "postprocessing": {"output_format": "xyxy_score_cls", "confidence_threshold": 0.3},
        }
        res_yolo = client.post(
            "/api/v1/ai/models/custom",
            headers=HEADERS,
            data={"manifest": json.dumps(manifest_yolo)},
            files={"model_file": ("yolox.onnx", build_constant_yolo_onnx(size=64), "application/octet-stream")},
        )
        assert res_yolo.status_code == 201, res_yolo.text

        # 3. Valid custom NER ONNX with tokenizer.json + config.json
        manifest_ner = {
            "schema_version": "1.0",
            "id": "custom-ner-v1",
            "name": "Custom Turkish NER",
            "version": "1.0.0",
            "task_type": "span_annotation",
            "adapter": "token_ner",
            "license": "MIT",
            "classes": ["O", "B-PER", "I-PER", "B-LOC", "I-LOC"],
        }
        cfg = {"id2label": {"0": "O", "1": "B-PER", "2": "I-PER", "3": "B-LOC", "4": "I-LOC"}}
        res_ner = client.post(
            "/api/v1/ai/models/custom",
            headers=HEADERS,
            data={"manifest": json.dumps(manifest_ner)},
            files={
                "model_file": ("ner.onnx", build_constant_ner_onnx(), "application/octet-stream"),
                "tokenizer_file": ("tokenizer.json", build_minimal_wordlevel_tokenizer_json(), "application/json"),
                "config_file": ("config.json", json.dumps(cfg).encode("utf-8"), "application/json"),
            },
        )
        assert res_ner.status_code == 201, res_ner.text


def test_custom_model_security_and_compatibility_rejections(tmp_path: Path) -> None:
    app = create_app(tmp_path / "data", models_directory=tmp_path / "models")
    base_manifest = {
        "schema_version": "1.0",
        "id": "bad-model",
        "name": "Bad Model",
        "version": "1.0.0",
        "task_type": "image_classification",
        "adapter": "image_classifier",
        "license": "MIT",
        "classes": ["a", "b"],
    }
    with TestClient(app, base_url="http://127.0.0.1") as client:
        # Reject pickle / Python / executable files
        for bad_name, bad_bytes in [
            ("weights.pkl", b"\x80\x04\x95\x00"),
            ("evil.py", b"import os; os.system('echo pwn')"),
            ("tool.exe", b"MZ\x90\x00" + b"\x00" * 32),
        ]:
            r = client.post(
                "/api/v1/ai/models/custom",
                headers=HEADERS,
                data={"manifest": json.dumps(base_manifest)},
                files={"model_file": (bad_name, bad_bytes, "application/octet-stream")},
            )
            assert r.status_code == 422
            assert r.json()["code"] == "unsupported_model_format"

        # Reject corrupt non-ONNX bytes disguised as .onnx
        r_corrupt = client.post(
            "/api/v1/ai/models/custom",
            headers=HEADERS,
            data={"manifest": json.dumps(base_manifest)},
            files={"model_file": ("fake.onnx", b"not an onnx protobuf file at all!!", "application/octet-stream")},
        )
        assert r_corrupt.status_code == 422
        assert r_corrupt.json()["code"] == "invalid_onnx_file"

        # Reject external tensor file reference (path exfiltration vector)
        r_ext = client.post(
            "/api/v1/ai/models/custom",
            headers=HEADERS,
            data={"manifest": json.dumps(base_manifest)},
            files={"model_file": ("ext.onnx", build_malicious_external_data_onnx(), "application/octet-stream")},
        )
        assert r_ext.status_code == 422
        assert r_ext.json()["code"] == "external_data_not_allowed"

        # Reject untrusted custom operator domain
        r_dom = client.post(
            "/api/v1/ai/models/custom",
            headers=HEADERS,
            data={"manifest": json.dumps(base_manifest)},
            files={"model_file": ("customop.onnx", build_custom_domain_onnx(), "application/octet-stream")},
        )
        assert r_dom.status_code == 422
        assert r_dom.json()["code"] == "custom_onnx_operators_not_allowed"

        # Reject adapter/task mismatch
        mismatch = {**base_manifest, "task_type": "object_detection", "adapter": "image_classifier"}
        r_mis = client.post(
            "/api/v1/ai/models/custom",
            headers=HEADERS,
            data={"manifest": json.dumps(mismatch)},
            files={"model_file": ("m.onnx", build_constant_classifier_onnx(), "application/octet-stream")},
        )
        assert r_mis.status_code == 422
        assert r_mis.json()["code"] == "adapter_task_mismatch"

        # Reject missing tokenizer for text adapter
        text_no_tok = {**base_manifest, "task_type": "span_annotation", "adapter": "token_ner"}
        r_tok = client.post(
            "/api/v1/ai/models/custom",
            headers=HEADERS,
            data={"manifest": json.dumps(text_no_tok)},
            files={"model_file": ("ner.onnx", build_constant_ner_onnx(), "application/octet-stream")},
        )
        assert r_tok.status_code == 422
        assert r_tok.json()["code"] == "tokenizer_required"

        # Reject incompatible I/O (1-output classifier fed to RT-DETR 2-output adapter)
        bad_io = {**base_manifest, "task_type": "object_detection", "adapter": "rtdetr_det"}
        r_io = client.post(
            "/api/v1/ai/models/custom",
            headers=HEADERS,
            data={"manifest": json.dumps(bad_io)},
            files={"model_file": ("cls.onnx", build_constant_classifier_onnx(), "application/octet-stream")},
        )
        assert r_io.status_code == 422
        assert r_io.json()["code"] == "incompatible_model_io"

        # Reject reserved ready-catalog model ID
        reserved = {**base_manifest, "id": "mobilenetv3-small-in1k"}
        r_res = client.post(
            "/api/v1/ai/models/custom",
            headers=HEADERS,
            data={"manifest": json.dumps(reserved)},
            files={"model_file": ("cls.onnx", build_constant_classifier_onnx(), "application/octet-stream")},
        )
        assert r_res.status_code == 409
        assert r_res.json()["code"] == "model_id_reserved"

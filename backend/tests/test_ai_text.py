import io
import json
from pathlib import Path
import time
import zipfile

from fastapi.testclient import TestClient

from openlabel.ai.adapters.text import align_tokens_to_text, decode_bio_spans
from openlabel.main import create_app
from tests.onnx_helpers import (
    build_constant_ner_onnx,
    build_constant_text_classifier_onnx,
    build_minimal_wordlevel_tokenizer_json,
)


HEADERS = {"Origin": "http://127.0.0.1", "X-OpenLabel-Client": "web"}


def _wait_job(client: TestClient, job_id: str, timeout: float = 10.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = client.get(f"/api/v1/ai/jobs/{job_id}").json()
        if job["status"] in {"completed", "failed", "cancelled"}:
            return job
        time.sleep(0.05)
    raise AssertionError(f"Job {job_id} timed out")


def test_unicode_turkish_emoji_token_alignment_and_bio_decoding() -> None:
    text = "🚀 Ayşe Yılmaz\nİstanbul'da çalışıyor 🇹🇷"
    tokens = ["[CLS]", "🚀", "Ay", "##şe", "Yılmaz", "İstanbul", "'", "da", "çalışıyor", "🇹🇷", "[SEP]"]
    offsets = align_tokens_to_text(text, tokens)
    # Verify every non-special token aligns to exact Python Unicode code-point slice
    assert text[offsets[1][0] : offsets[1][1]] == "🚀"
    assert text[offsets[2][0] : offsets[2][1]] == "Ay"
    assert text[offsets[3][0] : offsets[3][1]] == "şe"
    assert text[offsets[4][0] : offsets[4][1]] == "Yılmaz"
    assert text[offsets[5][0] : offsets[5][1]] == "İstanbul"

    id2label = {0: "O", 1: "B-PER", 2: "I-PER", 3: "B-LOC"}
    tag_ids = [0, 0, 1, 2, 2, 3, 0, 0, 0, 0, 0]
    scores = [0.99] * len(tokens)
    spans = decode_bio_spans(text, offsets, tag_ids, scores, id2label, threshold=0.5)
    assert len(spans) == 2
    assert spans[0][0] == "PER" and text[spans[0][1] : spans[0][2]] == "Ayşe Yılmaz"
    assert spans[1][0] == "LOC" and text[spans[1][1] : spans[1][2]] == "İstanbul"


def test_text_classification_zero_shot_and_sentiment_and_ner_with_export_isolation(tmp_path: Path) -> None:
    app = create_app(tmp_path / "data", models_directory=tmp_path / "models")
    with TestClient(app, base_url="http://127.0.0.1") as client:
        # 1. Sentiment analysis project (template) + fixed sequence classifier
        sent_proj = client.post(
            "/api/v1/projects",
            json={"name": "Duygu AI", "task_type": "text_classification", "template": "sentiment_analysis"},
            headers=HEADERS,
        ).json()
        spid = sent_proj["id"]
        up = client.post(
            f"/api/v1/projects/{spid}/texts",
            headers=HEADERS,
            files=[("files", ("reviews.txt", "Harika ürün 🚀\nÇok kötü hizmet\nNötr test satırı".encode("utf-8"), "text/plain"))],
            data={"txt_mode": "lines"},
        )
        assert up.status_code == 200
        text_items = client.get(f"/api/v1/projects/{spid}/texts").json()["items"]
        assert len(text_items) == 3
        t0, t1, t_val = text_items[0]["id"], text_items[1]["id"], text_items[2]["id"]
        assert client.put(
            f"/api/v1/projects/{spid}/texts/{t_val}/annotation-set",
            headers=HEADERS,
            json={"classification_label_id": None, "spans": [], "status": "negative", "split": "val", "base_revision": 0},
        ).status_code == 200

        manifest_sent = {
            "schema_version": "1.0",
            "id": "test-sentiment",
            "name": "Test Multilingual Sentiment",
            "version": "1.0.0",
            "task_type": "sentiment_analysis",
            "supported_tasks": ["sentiment_analysis", "text_classification"],
            "adapter": "sequence_classifier",
            "license": "Apache-2.0",
            "languages": ["tr", "en"],
            "classes": ["Positive", "Negative", "Neutral"],
            "postprocessing": {
                "confidence_threshold": 0.2,
                "label_map": {
                    "Very Negative": "Negative",
                    "Negative": "Negative",
                    "Neutral": "Neutral",
                    "Positive": "Positive",
                    "Very Positive": "Positive",
                },
            },
        }
        cfg_sent = {"id2label": {"0": "Very Negative", "1": "Very Positive", "2": "Neutral"}}
        r_imp = client.post(
            "/api/v1/ai/models/custom",
            headers=HEADERS,
            data={"manifest": json.dumps(manifest_sent)},
            files={
                "model_file": ("sent.onnx", build_constant_text_classifier_onnx((-1.0, 4.0, -0.5)), "application/octet-stream"),
                "tokenizer_file": ("tokenizer.json", build_minimal_wordlevel_tokenizer_json(), "application/json"),
                "config_file": ("config.json", json.dumps(cfg_sent).encode("utf-8"), "application/json"),
            },
        )
        assert r_imp.status_code == 201, r_imp.text

        # Batch sentiment prediction across both texts
        bjob = client.post(f"/api/v1/projects/{spid}/ai/batch", headers=HEADERS, json={"model_id": "test-sentiment"}).json()
        done = _wait_job(client, bjob["id"])
        assert done["status"] == "completed"
        assert done["result"]["processed"] == 2

        sugs = client.get(f"/api/v1/projects/{spid}/ai/suggestions?target_type=text&target_id={t0}").json()
        assert sugs[0]["suggested_label"] == "Positive"
        assert sugs[0]["mapped_label_id"] is not None

        # Approve suggestion on t0, assign split=train, leave t1 unapproved
        appr = client.post(
            f"/api/v1/projects/{spid}/ai/suggestions/approve",
            headers=HEADERS,
            json={"suggestion_ids": [sugs[0]["id"]]},
        )
        assert appr.status_code == 200
        t0_detail = client.get(f"/api/v1/projects/{spid}/texts/{t0}").json()
        assert client.put(
            f"/api/v1/projects/{spid}/texts/{t0}/annotation-set",
            headers=HEADERS,
            json={
                "classification_label_id": t0_detail["classification_label_id"],
                "spans": [],
                "status": "labeled",
                "split": "train",
                "base_revision": t0_detail["revision"],
            },
        ).status_code == 200

        # Export OpenLabel JSON: t0 is labeled, t1 MUST NOT be exported (unapproved suggestion excluded!)
        prev = client.get(f"/api/v1/projects/{spid}/exports/preview?format=openlabel_json").json()
        exp = client.post(f"/api/v1/projects/{spid}/exports", json={"format": "openlabel_json", "token": prev["token"]}, headers=HEADERS)
        assert exp.status_code == 200, exp.text
        with zipfile.ZipFile(io.BytesIO(exp.content)) as zf:
            doc = json.loads(zf.read("openlabel.json"))
            exported_ids = {item["id"] for item in doc["items"]}
            assert t0 in exported_ids
            assert t1 not in exported_ids
            t0_exported = next(item for item in doc["items"] if item["id"] == t0)
            assert t0_exported["classification"]["label_name"] == "Positive"

        # 2. Zero-shot NLI text classification with custom project classes
        zs_proj = client.post("/api/v1/projects", json={"name": "ZeroShot", "task_type": "text_classification"}, headers=HEADERS).json()
        zpid = zs_proj["id"]
        lbl_tech = client.post(f"/api/v1/projects/{zpid}/labels", json={"name": "Teknoloji"}, headers=HEADERS).json()
        client.post(f"/api/v1/projects/{zpid}/labels", json={"name": "Spor"}, headers=HEADERS)
        client.post(
            f"/api/v1/projects/{zpid}/texts",
            headers=HEADERS,
            files=[("files", ("doc.txt", "OpenLabel is a local annotation tool.".encode("utf-8"), "text/plain"))],
        )
        ztid = client.get(f"/api/v1/projects/{zpid}/texts").json()["items"][0]["id"]

        manifest_zs = {
            "schema_version": "1.0",
            "id": "test-zeroshot",
            "name": "Test Zero-Shot",
            "version": "1.0.0",
            "task_type": "text_classification",
            "adapter": "zero_shot_nli",
            "license": "MIT",
            "fixed_classes": False,
            "languages": ["tr", "en"],
        }
        r_zs = client.post(
            "/api/v1/ai/models/custom",
            headers=HEADERS,
            data={"manifest": json.dumps(manifest_zs)},
            files={
                "model_file": ("nli.onnx", build_constant_text_classifier_onnx((3.0, 0.0, -2.0)), "application/octet-stream"),
                "tokenizer_file": ("tokenizer.json", build_minimal_wordlevel_tokenizer_json(), "application/json"),
            },
        )
        assert r_zs.status_code == 201, r_zs.text
        zpred = client.post(
            f"/api/v1/projects/{zpid}/ai/predict",
            headers=HEADERS,
            json={"target_type": "text", "target_id": ztid, "model_id": "test-zeroshot", "threshold": 0.1},
        )
        assert zpred.status_code == 200
        assert any(s["mapped_label_id"] == lbl_tech["id"] for s in zpred.json()["suggestions"])

        # 3. NER span annotation with Turkish + emoji code points
        ner_proj = client.post("/api/v1/projects", json={"name": "NER AI", "task_type": "span_annotation"}, headers=HEADERS).json()
        npid = ner_proj["id"]
        lbl_per = client.post(f"/api/v1/projects/{npid}/labels", json={"name": "PER"}, headers=HEADERS).json()
        lbl_loc = client.post(f"/api/v1/projects/{npid}/labels", json={"name": "LOC"}, headers=HEADERS).json()
        sample_tr = "🚀 Ayşe Ankara çalışıyor"
        client.post(
            f"/api/v1/projects/{npid}/texts",
            headers=HEADERS,
            files=[("files", ("ner.txt", sample_tr.encode("utf-8"), "text/plain"))],
        )
        ntid = client.get(f"/api/v1/projects/{npid}/texts").json()["items"][0]["id"]

        manifest_ner = {
            "schema_version": "1.0",
            "id": "test-ner",
            "name": "Test NER",
            "version": "1.0.0",
            "task_type": "span_annotation",
            "adapter": "token_ner",
            "license": "AFL-3.0",
            "classes": ["PER", "LOC"],
        }
        cfg_ner = {"id2label": {"0": "O", "1": "B-PER", "2": "I-PER", "3": "B-LOC", "4": "I-LOC"}}
        # Tokens: [0:"🚀", 1:"Ayşe", 2:"Ankara", 3:"çalışıyor"] -> tag_pattern (0, 1, 3, 0)
        r_ner = client.post(
            "/api/v1/ai/models/custom",
            headers=HEADERS,
            data={"manifest": json.dumps(manifest_ner)},
            files={
                "model_file": ("ner.onnx", build_constant_ner_onnx(seq_len=4, tag_pattern=(0, 1, 3, 0)), "application/octet-stream"),
                "tokenizer_file": ("tokenizer.json", build_minimal_wordlevel_tokenizer_json(), "application/json"),
                "config_file": ("config.json", json.dumps(cfg_ner).encode("utf-8"), "application/json"),
            },
        )
        assert r_ner.status_code == 201, r_ner.text

        npred = client.post(
            f"/api/v1/projects/{npid}/ai/predict",
            headers=HEADERS,
            json={"target_type": "text", "target_id": ntid, "model_id": "test-ner", "threshold": 0.5},
        )
        assert npred.status_code == 200, npred.text
        nsugs = npred.json()["suggestions"]
        assert len(nsugs) == 2
        by_lbl = {s["suggested_label"]: s for s in nsugs}
        assert by_lbl["PER"]["mapped_label_id"] == lbl_per["id"]
        assert sample_tr[by_lbl["PER"]["payload"]["start"] : by_lbl["PER"]["payload"]["end"]] == "Ayşe"
        assert by_lbl["LOC"]["mapped_label_id"] == lbl_loc["id"]
        assert sample_tr[by_lbl["LOC"]["payload"]["start"] : by_lbl["LOC"]["payload"]["end"]] == "Ankara"

        # Approve both NER spans and verify saved text detail
        nappr = client.post(
            f"/api/v1/projects/{npid}/ai/suggestions/approve",
            headers=HEADERS,
            json={"suggestion_ids": [s["id"] for s in nsugs]},
        )
        assert nappr.status_code == 200
        ndetail = client.get(f"/api/v1/projects/{npid}/texts/{ntid}").json()
        assert len(ndetail["spans"]) == 2

"""Comprehensive schema, Unicode, split, and round-trip export verification for all 5 Labelvion formats."""

from __future__ import annotations

import csv
import io
import json
import zipfile

import cv2
import numpy as np
from fastapi.testclient import TestClient

from labelvion.main import create_app


HEADERS = {"X-Labelvion-Client": "web", "Origin": "http://127.0.0.1"}


def _make_png(color_bgr: tuple[int, int, int]) -> bytes:
    img = np.full((120, 160, 3), (240, 240, 240), dtype=np.uint8)
    cv2.rectangle(img, (24, 20), (104, 92), color_bgr, -1)
    ok, buf = cv2.imencode(".png", img)
    assert ok
    return buf.tobytes()


def _split_all(client: TestClient, project_id: str) -> None:
    preview = client.post(
        f"/api/v1/projects/{project_id}/splits",
        json={"action": "preview", "train": 50, "val": 50, "test": 0, "seed": 42},
    )
    assert preview.status_code == 200, preview.text
    applied = client.post(
        f"/api/v1/projects/{project_id}/splits",
        json={
            "action": "apply",
            "train": 50,
            "val": 50,
            "test": 0,
            "seed": 42,
            "token": preview.json()["token"],
        },
    )
    assert applied.status_code == 200, applied.text


def _export_zip(client: TestClient, project_id: str, fmt: str) -> bytes:
    preview = client.get(f"/api/v1/projects/{project_id}/exports/preview")
    assert preview.status_code == 200, preview.text
    assert preview.json()["ready"] is True, preview.text
    resp = client.post(
        f"/api/v1/projects/{project_id}/exports",
        json={"format": fmt, "token": preview.json()["token"]},
    )
    assert resp.status_code == 200, resp.text
    return resp.content


def test_yolo_and_coco_export_and_roundtrip_import(tmp_path):
    app = create_app(tmp_path / "data", models_directory=tmp_path / "models")
    with TestClient(app, base_url="http://127.0.0.1", headers=HEADERS) as client:
        proj = client.post("/api/v1/projects", json={"name": "Export Detection", "task_type": "object_detection"}).json()
        pid = proj["id"]
        lbl_tr = client.post(f"/api/v1/projects/{pid}/labels", json={"name": "Araç"}).json()["id"]
        lbl_em = client.post(f"/api/v1/projects/{pid}/labels", json={"name": "Şehir"}).json()["id"]

        a1 = client.post(f"/api/v1/projects/{pid}/assets", files={"files": ("img-1.png", _make_png((200, 60, 40)), "image/png")}).json()[0]["asset_id"]
        a2 = client.post(f"/api/v1/projects/{pid}/assets", files={"files": ("img-2.png", _make_png((40, 160, 60)), "image/png")}).json()[0]["asset_id"]

        r1 = client.put(
            f"/api/v1/projects/{pid}/assets/{a1}/annotation-set",
            json={
                "base_revision": 0,
                "status": "labeled",
                "split": "unassigned",
                "annotations": [{"id": "box1", "label_id": lbl_tr, "x": 0.15, "y": 0.2, "width": 0.5, "height": 0.6}],
            },
        )
        assert r1.status_code == 200, r1.text
        r2 = client.put(
            f"/api/v1/projects/{pid}/assets/{a2}/annotation-set",
            json={
                "base_revision": 0,
                "status": "labeled",
                "split": "unassigned",
                "annotations": [{"id": "box2", "label_id": lbl_em, "x": 0.2, "y": 0.15, "width": 0.45, "height": 0.55}],
            },
        )
        assert r2.status_code == 200, r2.text
        _split_all(client, pid)

        # YOLO export + round-trip re-import
        yolo_bytes = _export_zip(client, pid, "yolo")
        with zipfile.ZipFile(io.BytesIO(yolo_bytes)) as z:
            assert z.testzip() is None
            yaml_names = [n for n in z.namelist() if n.endswith(".yaml")]
            assert len(yaml_names) == 1
            yaml_txt = z.read(yaml_names[0]).decode("utf-8")
            assert "Araç" in yaml_txt and "Şehir" in yaml_txt
            txt_files = [n for n in z.namelist() if n.endswith(".txt") and "labels/" in n]
            assert len(txt_files) == 2

        yolo_prev = client.post(
            "/api/v1/dataset-imports/yolo/preview",
            files={"archive": ("yolo.zip", yolo_bytes, "application/zip")},
            data={"name": "YOLO Roundtrip"},
        )
        assert yolo_prev.status_code == 200, yolo_prev.text
        yolo_imp = client.post(
            "/api/v1/dataset-imports/yolo",
            files={"archive": ("yolo.zip", yolo_bytes, "application/zip")},
            data={"name": "YOLO Roundtrip", "token": yolo_prev.json()["token"]},
        )
        assert yolo_imp.status_code == 201, yolo_imp.text
        assert yolo_prev.json()["images"] == 2
        assert yolo_prev.json()["boxes"] == 2

        # COCO export + round-trip re-import
        coco_bytes = _export_zip(client, pid, "coco")
        with zipfile.ZipFile(io.BytesIO(coco_bytes)) as z:
            assert z.testzip() is None
            json_files = [n for n in z.namelist() if n.endswith(".json")]
            assert len(json_files) >= 1
            for jf in json_files:
                payload = json.loads(z.read(jf).decode("utf-8"))
                assert "images" in payload and "annotations" in payload and "categories" in payload
                cat_names = {c["name"] for c in payload["categories"]}
                assert {"Araç", "Şehir"}.issubset(cat_names)

        coco_prev = client.post(
            "/api/v1/dataset-imports/coco/preview",
            files={"archive": ("coco.zip", coco_bytes, "application/zip")},
            data={"name": "COCO Roundtrip"},
        )
        assert coco_prev.status_code == 200, coco_prev.text
        coco_imp = client.post(
            "/api/v1/dataset-imports/coco",
            files={"archive": ("coco.zip", coco_bytes, "application/zip")},
            data={"name": "COCO Roundtrip", "token": coco_prev.json()["token"]},
        )
        assert coco_imp.status_code == 201, coco_imp.text
        assert coco_prev.json()["images"] == 2
        assert coco_prev.json()["boxes"] == 2


def test_imagefolder_and_csv_classification_exports(tmp_path):
    app = create_app(tmp_path / "data", models_directory=tmp_path / "models")
    with TestClient(app, base_url="http://127.0.0.1", headers=HEADERS) as client:
        proj = client.post("/api/v1/projects", json={"name": "Export Cls", "task_type": "image_classification"}).json()
        pid = proj["id"]
        l1 = client.post(f"/api/v1/projects/{pid}/labels", json={"name": "Güneşli"}).json()["id"]
        l2 = client.post(f"/api/v1/projects/{pid}/labels", json={"name": "Yağmurlu"}).json()["id"]

        a1 = client.post(f"/api/v1/projects/{pid}/assets", files={"files": ("sun.png", _make_png((50, 210, 240)), "image/png")}).json()[0]["asset_id"]
        a2 = client.post(f"/api/v1/projects/{pid}/assets", files={"files": ("rain.png", _make_png((180, 120, 60)), "image/png")}).json()[0]["asset_id"]

        r1 = client.put(f"/api/v1/projects/{pid}/assets/{a1}/annotation-set", json={"base_revision": 0, "status": "labeled", "split": "unassigned", "annotations": [], "classification_label_id": l1})
        r2 = client.put(f"/api/v1/projects/{pid}/assets/{a2}/annotation-set", json={"base_revision": 0, "status": "labeled", "split": "unassigned", "annotations": [], "classification_label_id": l2})
        assert r1.status_code == 200, r1.text
        assert r2.status_code == 200, r2.text
        _split_all(client, pid)

        folder_bytes = _export_zip(client, pid, "folder_cls")
        with zipfile.ZipFile(io.BytesIO(folder_bytes)) as z:
            assert z.testzip() is None
            names = z.namelist()
            assert any("train/" in n for n in names)
            assert any("val/" in n for n in names)
            assert any(n.endswith(".png") for n in names)

        csv_bytes = _export_zip(client, pid, "csv_cls")
        with zipfile.ZipFile(io.BytesIO(csv_bytes)) as z:
            assert z.testzip() is None
            csv_name = next(n for n in z.namelist() if n.endswith(".csv"))
            rows = list(csv.DictReader(io.StringIO(z.read(csv_name).decode("utf-8"))))
            assert len(rows) == 2
            assert {r["split"] for r in rows} == {"train", "val"}
            assert {r["class_name"] for r in rows} == {"Güneşli", "Yağmurlu"}


def test_text_csv_and_labelvion_json_exports_with_unicode_and_formula_guard(tmp_path):
    app = create_app(tmp_path / "data", models_directory=tmp_path / "models")
    with TestClient(app, base_url="http://127.0.0.1", headers=HEADERS) as client:
        proj = client.post("/api/v1/projects", json={"name": "NER Export", "task_type": "span_annotation"}).json()
        pid = proj["id"]
        lbl = client.post(f"/api/v1/projects/{pid}/labels", json={"name": "Kişi"}).json()["id"]

        t1 = "=🚀 Çiğdem İstanbul'da çalışıyor."
        t2 = "Ankara ekibi Labelvion kullanıyor."
        client.post(f"/api/v1/projects/{pid}/texts", files={"files": ("t1.txt", t1.encode("utf-8"), "text/plain")})
        client.post(f"/api/v1/projects/{pid}/texts", files={"files": ("t2.txt", t2.encode("utf-8"), "text/plain")})

        items = client.get(f"/api/v1/projects/{pid}/texts").json()["items"]
        id_by_name = {it["original_name"]: it["id"] for it in items}
        start_c = t1.index("Çiğdem")
        end_c = start_c + len("Çiğdem")

        r1 = client.put(
            f"/api/v1/projects/{pid}/texts/{id_by_name['t1.txt']}/annotation-set",
            json={
                "base_revision": 0,
                "status": "labeled",
                "split": "unassigned",
                "spans": [{"id": "sp1", "label_id": lbl, "start": start_c, "end": end_c}],
            },
        )
        assert r1.status_code == 200, r1.text
        r2 = client.put(
            f"/api/v1/projects/{pid}/texts/{id_by_name['t2.txt']}/annotation-set",
            json={
                "base_revision": 0,
                "status": "labeled",
                "split": "unassigned",
                "spans": [{"id": "sp2", "label_id": lbl, "start": t2.index("Ankara"), "end": t2.index("Ankara") + len("Ankara")}],
            },
        )
        assert r2.status_code == 200, r2.text
        _split_all(client, pid)

        csv_bytes = _export_zip(client, pid, "csv_text")
        with zipfile.ZipFile(io.BytesIO(csv_bytes)) as z:
            assert z.testzip() is None
            csv_name = next(n for n in z.namelist() if n.endswith(".csv"))
            raw = z.read(csv_name).decode("utf-8")
            assert "'=🚀 Çiğdem" in raw

        json_bytes = _export_zip(client, pid, "openlabel_json")
        with zipfile.ZipFile(io.BytesIO(json_bytes)) as z:
            assert z.testzip() is None
            json_name = next(n for n in z.namelist() if n.endswith(".json"))
            data = json.loads(z.read(json_name).decode("utf-8"))
            assert data["schema_version"] == "1.0"
            assert data["offset_unit"] == "unicode_code_point"
            exported_t1 = next(it for it in data["items"] if "Çiğdem" in it["text"])
            span = exported_t1["spans"][0]
            assert exported_t1["text"][span["start"]:span["end"]] == "Çiğdem"
            assert span.get("label_name") == "Kişi" or span.get("class_name") == "Kişi" or span.get("label") == "Kişi"
            assert exported_t1["split"] in {"train", "val"}

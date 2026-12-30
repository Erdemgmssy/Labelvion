import json
from pathlib import Path

import cv2
from fastapi.testclient import TestClient
import numpy as np

from openlabel.ai.adapters import PredictionItem
from openlabel.ai.suggestions import store_suggestions
from openlabel.main import create_app


HEADERS = {"Origin": "http://127.0.0.1", "X-OpenLabel-Client": "web"}


def _png_bytes() -> bytes:
    img = np.full((100, 100, 3), (80, 120, 160), dtype=np.uint8)
    ok, buf = cv2.imencode(".png", img)
    assert ok
    return bytes(buf)


def test_suggestion_review_lifecycle_bulk_edit_filter_and_stale_block(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    db_path = data_dir / "openlabel.sqlite3"
    app = create_app(data_dir, models_directory=tmp_path / "models")
    with TestClient(app, base_url="http://127.0.0.1") as client:
        proj = client.post("/api/v1/projects", json={"name": "Review AI", "task_type": "object_detection"}, headers=HEADERS).json()
        pid = proj["id"]
        lbl_a = client.post(f"/api/v1/projects/{pid}/labels", json={"name": "car"}, headers=HEADERS).json()
        lbl_b = client.post(f"/api/v1/projects/{pid}/labels", json={"name": "truck"}, headers=HEADERS).json()
        aid = client.post(
            f"/api/v1/projects/{pid}/assets",
            headers=HEADERS,
            files=[("files", ("road.png", _png_bytes(), "image/png"))],
        ).json()[0]["asset_id"]

        # Seed 3 suggestions with distinct confidences & model metadata
        stored = store_suggestions(
            db_path,
            pid,
            "asset",
            aid,
            0,
            [
                PredictionItem("object_detection", "car", 0.92, {"x": 10.0, "y": 10.0, "width": 25.0, "height": 20.0}, "rtdetr-r18vd-int8", "1.0.0"),
                PredictionItem("object_detection", "unknown_vehicle", 0.78, {"x": 45.0, "y": 20.0, "width": 30.0, "height": 25.0}, "rtdetr-r18vd-int8", "1.0.0"),
                PredictionItem("object_detection", "car", 0.31, {"x": 2.0, "y": 70.0, "width": 15.0, "height": 15.0}, "rtdetr-r18vd-int8", "1.0.0"),
            ],
        )
        assert len(stored) == 3
        s_high, s_unmapped, s_low = stored[0], stored[1], stored[2]
        assert s_high["model_id"] == "rtdetr-r18vd-int8"
        assert s_high["model_version"] == "1.0.0"
        assert s_unmapped["mapped_label_id"] is None

        # Filter by min_confidence
        filtered = client.get(f"/api/v1/projects/{pid}/ai/suggestions?target_type=asset&target_id={aid}&min_confidence=0.5").json()
        assert [s["id"] for s in filtered] == [s_high["id"], s_unmapped["id"]]

        # Approving unmapped suggestion is rejected until mapped
        bad_appr = client.post(
            f"/api/v1/projects/{pid}/ai/suggestions/approve",
            headers=HEADERS,
            json={"suggestion_ids": [s_unmapped["id"]]},
        )
        assert bad_appr.status_code == 422
        assert bad_appr.json()["code"] == "suggestion_label_unmapped"

        # Edit suggestion class AND box geometry before approving
        edited = client.patch(
            f"/api/v1/projects/{pid}/ai/suggestions/{s_unmapped['id']}",
            headers=HEADERS,
            json={
                "mapped_label_id": lbl_b["id"],
                "payload": {"x": 40.0, "y": 18.0, "width": 35.0, "height": 28.0},
            },
        )
        assert edited.status_code == 200
        assert edited.json()["mapped_label_id"] == lbl_b["id"]
        assert edited.json()["payload"]["width"] == 35.0

        # Reject the low-confidence suggestion
        rej = client.post(
            f"/api/v1/projects/{pid}/ai/suggestions/reject",
            headers=HEADERS,
            json={"suggestion_ids": [s_low["id"]]},
        )
        assert rej.status_code == 200 and rej.json()["rejected"] == 1

        # Bulk approve s_high and s_unmapped together
        bulk = client.post(
            f"/api/v1/projects/{pid}/ai/suggestions/approve",
            headers=HEADERS,
            json={"suggestion_ids": [s_high["id"], s_unmapped["id"]]},
        )
        assert bulk.status_code == 200
        assert bulk.json()["approved"] == 2
        assert bulk.json()["revision"] == 1
        detail = client.get(f"/api/v1/projects/{pid}/assets/{aid}").json()
        assert len(detail["annotations"]) == 2
        assert {b["label_id"] for b in detail["annotations"]} == {lbl_a["id"], lbl_b["id"]}

        # Stale revision protection: create suggestion at rev 1, manually mutate asset to rev 2, then try to approve!
        stale_sugs = store_suggestions(
            db_path,
            pid,
            "asset",
            aid,
            1,
            [PredictionItem("object_detection", "car", 0.88, {"x": 5.0, "y": 5.0, "width": 10.0, "height": 10.0}, "rtdetr-r18vd-int8", "1.0.0")],
        )
        manual_update = client.put(
            f"/api/v1/projects/{pid}/assets/{aid}/annotation-set",
            headers=HEADERS,
            json={
                "annotations": detail["annotations"],
                "status": "labeled",
                "split": "train",
                "base_revision": 1,
            },
        )
        assert manual_update.status_code == 200
        assert manual_update.json()["revision"] == 2

        stale_attempt = client.post(
            f"/api/v1/projects/{pid}/ai/suggestions/approve",
            headers=HEADERS,
            json={"suggestion_ids": [stale_sugs[0]["id"]]},
        )
        assert stale_attempt.status_code == 409
        assert stale_attempt.json()["code"] == "suggestion_stale"

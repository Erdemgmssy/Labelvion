import asyncio
from io import BytesIO
import json
from zipfile import ZipFile

import pytest

from labelvion.api.annotations import polygon_area, polygon_bounds
from labelvion.storage import database
from test_annotations import box, payload, setup
from test_stage2 import WRITE, client_for, file, image_bytes, project


def poly(label: str, points: list[list[float]], **changes):
    x, y, width, height = polygon_bounds(points)
    return {
        "id": "poly-1",
        "label_id": label,
        "x": x,
        "y": y,
        "width": width,
        "height": height,
        "points": points,
        **changes,
    }


def test_polygon_crud_validation_and_persistence(tmp_path):
    async def run():
        async with client_for(tmp_path) as client:
            path, label = await setup(client, tmp_path)
            asset = f"{path}/assets/asset0"
            triangle = [[10.0, 20.0], [110.0, 20.0], [60.0, 120.0]]
            item = poly(label, triangle)

            # Save polygon and verify response & persistence after restart.
            saved = await client.put(
                f"{asset}/annotation-set",
                headers=WRITE,
                json=payload(label, annotations=[item]),
            )
            assert saved.status_code == 200, saved.text
            body = saved.json()
            assert body["revision"] == 1
            assert body["annotations"] == [item]

            # Update polygon vertex & add a box alongside it.
            quad = [[10.0, 20.0], [110.0, 20.0], [120.0, 120.0], [20.0, 100.0]]
            updated_poly = poly(label, quad, id="poly-1")
            rect = box(label, id="box-2", x=200, y=50, width=40, height=30)
            updated = await client.put(
                f"{asset}/annotation-set",
                headers=WRITE,
                json=payload(label, annotations=[updated_poly, rect], base_revision=1),
            )
            assert updated.status_code == 200, updated.text
            assert updated.json()["annotations"] == [updated_poly, rect]

            # Invalid polygons must be rejected.
            bad_cases = [
                poly(label, [[10, 10], [20, 20]]),  # too few points
                {**item, "points": [[10, 10], [20, 10], [30, 10]], "x": 10, "y": 10, "width": 20, "height": 1},  # collinear
                {**item, "x": 0},  # bbox mismatch
                poly(label, [[10, 10], [700, 10], [100, 100]]),  # out of bounds (width=640)
            ]
            for bad in bad_cases:
                res = await client.put(
                    f"{asset}/annotation-set",
                    headers=WRITE,
                    json=payload(label, annotations=[bad], base_revision=2),
                )
                assert res.status_code == 422, res.text
                assert res.json()["code"] in {"invalid_annotation_set", "box_out_of_bounds"}

            # Delete polygon by switching to negative; verify cascade cleans annotation_polygons.
            cleared = await client.put(
                f"{asset}/annotation-set",
                headers=WRITE,
                json={"annotations": [], "status": "negative", "split": "train", "base_revision": 2},
            )
            assert cleared.status_code == 200
            with database.connect(tmp_path / "openlabel.sqlite3", read_only=True) as conn:
                assert conn.execute("SELECT count(*) FROM annotation_polygons").fetchone()[0] == 0

        # Re-open app and check persisted polygon still loads cleanly.
        async with client_for(tmp_path) as restarted:
            restored = await restarted.put(
                f"{asset}/annotation-set",
                headers=WRITE,
                json=payload(label, annotations=[item], base_revision=3),
            )
            assert restored.status_code == 200
            assert (await restarted.get(asset)).json()["annotations"] == [item]

    asyncio.run(run())


def test_yolo_seg_and_coco_seg_exports(tmp_path):
    async def run():
        async with client_for(tmp_path) as client:
            path = await project(client, "Segmentasyon Projesi")
            leaf = (await client.post(f"{path}/labels", headers=WRITE, json={"name": "Yaprak"})).json()["id"]
            stem = (await client.post(f"{path}/labels", headers=WRITE, json={"name": "Gövde"})).json()["id"]

            uploaded = await client.post(f"{path}/assets", headers=WRITE, files=[
                file("train1.png", image_bytes(color=10)),
                file("val1.png", image_bytes(color=30)),
                file("test1.png", image_bytes(color=50)),
            ])
            ids = [row["asset_id"] for row in uploaded.json()]

            # Image size is 30x18.
            tri = [[3.0, 2.0], [15.0, 2.0], [9.0, 14.0]]
            ann_poly = poly(leaf, tri, id="p-leaf")
            ann_box = box(stem, id="b-stem", x=18.0, y=4.0, width=6.0, height=8.0)

            assert (await client.put(
                f"{path}/assets/{ids[0]}/annotation-set",
                headers=WRITE,
                json=payload(leaf, annotations=[ann_poly, ann_box], status="labeled", split="train"),
            )).status_code == 200
            assert (await client.put(
                f"{path}/assets/{ids[1]}/annotation-set",
                headers=WRITE,
                json=payload(leaf, annotations=[poly(leaf, [[2.0, 2.0], [10.0, 2.0], [10.0, 10.0], [2.0, 10.0]], id="p-val")],
                             status="labeled", split="val"),
            )).status_code == 200
            assert (await client.put(
                f"{path}/assets/{ids[2]}/annotation-set",
                headers=WRITE,
                json={"annotations": [], "status": "negative", "split": "test", "base_revision": 0},
            )).status_code == 200

            preview = (await client.get(f"{path}/exports/preview")).json()
            assert preview["ready"] is True

            # YOLO Segmentation export
            yolo_res = await client.post(f"{path}/exports", headers=WRITE, json={"format": "yolo_seg", "token": preview["token"]})
            assert yolo_res.status_code == 200, yolo_res.text
            assert yolo_res.headers["content-disposition"] == 'attachment; filename="labelvion-yolo_seg.zip"'
            with ZipFile(BytesIO(yolo_res.content)) as archive:
                assert archive.testzip() is None
                lines = [line.split() for line in archive.read(f"labels/train/{ids[0]}.txt").decode("utf-8").splitlines()]
                assert len(lines) == 2
                poly_parts = next(parts for parts in lines if parts[0] == "0")
                coords = list(map(float, poly_parts[1:]))
                assert len(coords) == 6  # 3 vertices * 2
                assert [coords[i] * (30 if i % 2 == 0 else 18) for i in range(6)] == pytest.approx([3.0, 2.0, 15.0, 2.0, 9.0, 14.0])
                # Box fallback to 4 corners
                box_parts = next(parts for parts in lines if parts[0] == "1")
                box_coords = list(map(float, box_parts[1:]))
                assert len(box_coords) == 8
                # Negative test file is empty
                assert archive.read(f"labels/test/{ids[2]}.txt") == b""

            # COCO Segmentation export
            coco_res = await client.post(f"{path}/exports", headers=WRITE, json={"format": "coco_seg", "token": preview["token"]})
            assert coco_res.status_code == 200, coco_res.text
            assert coco_res.headers["content-disposition"] == 'attachment; filename="labelvion-coco_seg.zip"'
            with ZipFile(BytesIO(coco_res.content)) as archive:
                assert archive.testzip() is None
                train = json.loads(archive.read("annotations/instances_train.json"))
                test = json.loads(archive.read("annotations/instances_test.json"))
                assert len(train["annotations"]) == 2
                poly_ann = next(a for a in train["annotations"] if a["category_id"] == 1)
                assert poly_ann["segmentation"] == [[3.0, 2.0, 15.0, 2.0, 9.0, 14.0]]
                assert poly_ann["area"] == pytest.approx(polygon_area(tri))  # 0.5 * 12 * 12 = 72
                assert poly_ann["bbox"] == [3.0, 2.0, 12.0, 12.0]
                assert poly_ann["iscrowd"] == 0
                box_ann = next(a for a in train["annotations"] if a["category_id"] == 2)
                assert box_ann["segmentation"] == [[18.0, 4.0, 24.0, 4.0, 24.0, 12.0, 18.0, 12.0]]
                assert box_ann["area"] == pytest.approx(48.0)
                assert test["annotations"] == []

    asyncio.run(run())

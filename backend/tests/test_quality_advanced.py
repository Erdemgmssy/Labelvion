import asyncio
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

import cv2
import numpy as np

from openlabel.imaging.images import hamming_distance, perceptual_hash
from openlabel.storage import database
from test_annotations import box, payload
from test_dataset_import import submit
from test_stage2 import WRITE, client_for, file, project


def pattern_image(kind: str, *, suffix: str = ".png", noise: int = 0) -> bytes:
    canvas = np.full((128, 128, 3), 240, dtype=np.uint8)
    if kind == "circle":
        cv2.circle(canvas, (64, 64), 40, (25, 80, 190), -1)
        cv2.rectangle(canvas, (10, 10), (35, 45), (40, 140, 60), -1)
    elif kind == "diagonal":
        for i in range(0, 128, 16):
            cv2.line(canvas, (i, 0), (127, 127 - i), (30, 30, 180), 4)
            cv2.line(canvas, (0, i), (127 - i, 127), (180, 40, 40), 4)
    elif kind == "checker":
        for y in range(0, 128, 16):
            for x in range(0, 128, 16):
                if ((x // 16) + (y // 16)) % 2 == 0:
                    canvas[y:y + 16, x:x + 16] = (20, 40, 60)
    elif kind == "bars":
        for x in range(0, 128, 24):
            canvas[:, x:x + 12] = (50, 120, 90)
        cv2.circle(canvas, (96, 32), 20, (200, 30, 30), -1)
    elif kind == "triangle":
        pts = np.array([[64, 14], [114, 110], [14, 110]], dtype=np.int32)
        cv2.fillPoly(canvas, [pts], (120, 30, 150))
    else:
        raise ValueError(kind)

    if noise:
        rng = np.random.default_rng(noise)
        delta = rng.integers(-6, 7, size=canvas.shape, dtype=np.int16)
        canvas = np.clip(canvas.astype(np.int16) + delta, 0, 255).astype(np.uint8)

    options = [cv2.IMWRITE_JPEG_QUALITY, 85] if suffix == ".jpg" else []
    ok, encoded = cv2.imencode(suffix, canvas, options)
    assert ok
    return encoded.tobytes()


def test_perceptual_hash_distinguishes_similar_and_distinct_images():
    base = cv2.imdecode(np.frombuffer(pattern_image("circle"), np.uint8), cv2.IMREAD_COLOR)
    noisy = cv2.imdecode(np.frombuffer(pattern_image("circle", noise=7), np.uint8), cv2.IMREAD_COLOR)
    jpeg = cv2.imdecode(np.frombuffer(pattern_image("circle", suffix=".jpg"), np.uint8), cv2.IMREAD_COLOR)
    other = cv2.imdecode(np.frombuffer(pattern_image("diagonal"), np.uint8), cv2.IMREAD_COLOR)
    checker = cv2.imdecode(np.frombuffer(pattern_image("checker"), np.uint8), cv2.IMREAD_COLOR)

    h_base = perceptual_hash(base)
    assert len(h_base) == 16
    assert hamming_distance(h_base, perceptual_hash(noisy)) <= 6
    assert hamming_distance(h_base, perceptual_hash(jpeg)) <= 6
    assert hamming_distance(h_base, perceptual_hash(other)) > 10
    assert hamming_distance(h_base, perceptual_hash(checker)) > 10


def test_quality_detects_similarity_leakage_inconsistent_similar_and_counter_examples(tmp_path):
    async def run():
        async with client_for(tmp_path) as client:
            path = await project(client, "Kalite Gelişmiş")
            cat = (await client.post(f"{path}/labels", headers=WRITE, json={"name": "Kedi"})).json()["id"]
            dog = (await client.post(f"{path}/labels", headers=WRITE, json={"name": "Köpek"})).json()["id"]

            uploaded = await client.post(f"{path}/assets", headers=WRITE, files=[
                file("circle_a.png", pattern_image("circle")),
                file("circle_b.jpg", pattern_image("circle", suffix=".jpg")),
                file("diagonal.png", pattern_image("diagonal")),
                file("checker.png", pattern_image("checker")),
            ])
            ids = [row["asset_id"] for row in uploaded.json()]
            assert all(ids)

            # Put similar pair in same split with SAME class -> similar_images only, no leakage, no inconsistency.
            assert (await client.put(f"{path}/assets/{ids[0]}/annotation-set", headers=WRITE,
                                     json=payload(cat, annotations=[box(cat, id="a1", x=20, y=20, width=40, height=40)],
                                                  status="labeled", split="train"))).status_code == 200
            assert (await client.put(f"{path}/assets/{ids[1]}/annotation-set", headers=WRITE,
                                     json=payload(cat, annotations=[box(cat, id="b1", x=20, y=20, width=40, height=40)],
                                                  status="labeled", split="train"))).status_code == 200
            assert (await client.put(f"{path}/assets/{ids[2]}/annotation-set", headers=WRITE,
                                     json=payload(dog, annotations=[box(dog, id="c1", x=10, y=10, width=50, height=50)],
                                                  status="labeled", split="train"))).status_code == 200
            assert (await client.put(f"{path}/assets/{ids[3]}/annotation-set", headers=WRITE,
                                     json=payload(dog, annotations=[box(dog, id="d1", x=15, y=15, width=50, height=50)],
                                                  status="labeled", split="val"))).status_code == 200

            clean_report = (await client.get(f"{path}/quality")).json()
            assert clean_report["ready"] is True
            clean_codes = {f["code"] for f in clean_report["findings"]}
            assert "similar_images" in clean_codes
            assert "cross_split_leakage" not in clean_codes
            assert "inconsistent_similar_labels" not in clean_codes
            assert len(clean_report["similar_pairs"]) == 1
            assert clean_report["similar_pairs"][0]["cross_split"] is False
            assert clean_report["summary"]["similar_pairs"] == 1
            assert clean_report["summary"]["cross_split_leaks"] == 0

            # Move circle_b to val AND change its label to dog -> triggers cross_split_leakage + inconsistent_similar_labels.
            assert (await client.put(f"{path}/assets/{ids[1]}/annotation-set", headers=WRITE,
                                     json=payload(dog, base_revision=1,
                                                  annotations=[box(dog, id="b2", x=20, y=20, width=40, height=40)],
                                                  status="labeled", split="val"))).status_code == 200
            leak_report = (await client.get(f"{path}/quality")).json()
            assert leak_report["ready"] is True
            leak_codes = {f["code"] for f in leak_report["findings"]}
            assert {"similar_images", "cross_split_leakage", "inconsistent_similar_labels"} <= leak_codes
            assert leak_report["similar_pairs"][0]["cross_split"] is True
            assert leak_report["summary"]["cross_split_leaks"] == 1

            # Also verify fallback phash computation when phash column is NULL (legacy v1 migrated database).
            with database.write_transaction(tmp_path / "openlabel.sqlite3") as connection:
                connection.execute("UPDATE assets SET phash = NULL")
            legacy_report = (await client.get(f"{path}/quality")).json()
            assert legacy_report["summary"]["similar_pairs"] == 1
            assert legacy_report["summary"]["cross_split_leaks"] == 1

    asyncio.run(run())


def test_quality_detects_class_imbalance_and_inconsistent_boxes_with_counter_examples(tmp_path):
    async def run():
        async with client_for(tmp_path) as client:
            path = await project(client, "Denge ve Tutarlılık")
            major = (await client.post(f"{path}/labels", headers=WRITE, json={"name": "Araba"})).json()["id"]
            minor = (await client.post(f"{path}/labels", headers=WRITE, json={"name": "Bisiklet"})).json()["id"]
            empty = (await client.post(f"{path}/labels", headers=WRITE, json={"name": "Otobüs"})).json()["id"]

            uploaded = await client.post(f"{path}/assets", headers=WRITE, files=[
                file("img1.png", pattern_image("circle")),
                file("img2.png", pattern_image("diagonal")),
                file("img3.png", pattern_image("checker")),
            ])
            ids = [row["asset_id"] for row in uploaded.json()]

            # Balanced setup: 2 major, 2 minor, non-overlapping normal boxes, no unused class? (empty has 0 -> unused_class).
            assert (await client.put(f"{path}/assets/{ids[0]}/annotation-set", headers=WRITE, json=payload(
                major, annotations=[
                    box(major, id="m1", x=10, y=10, width=30, height=30),
                    box(minor, id="n1", x=60, y=60, width=30, height=30),
                ], status="labeled", split="train",
            ))).status_code == 200
            assert (await client.put(f"{path}/assets/{ids[1]}/annotation-set", headers=WRITE, json=payload(
                major, annotations=[
                    box(major, id="m2", x=10, y=10, width=30, height=30),
                    box(minor, id="n2", x=60, y=60, width=30, height=30),
                    box(empty, id="e1", x=10, y=70, width=25, height=25),
                ], status="labeled", split="train",
            ))).status_code == 200
            assert (await client.put(f"{path}/assets/{ids[2]}/annotation-set", headers=WRITE, json=payload(
                major, annotations=[
                    box(major, id="m3", x=10, y=10, width=30, height=30),
                ], status="labeled", split="val",
            ))).status_code == 200

            balanced = (await client.get(f"{path}/quality")).json()
            balanced_codes = {f["code"] for f in balanced["findings"]}
            assert not (balanced_codes & {
                "class_imbalance", "unused_class", "class_absent_in_train",
                "tiny_box", "overlapping_different_classes", "near_duplicate_boxes",
            })

            # Now introduce: severe imbalance (6 major vs 1 minor), unused class (empty removed),
            # class_absent_in_train (minor only in val), tiny_box, overlapping_different_classes, near_duplicate_boxes.
            many_major = [box(major, id=f"mm{i}", x=5 + i * 20, y=5, width=15, height=15) for i in range(6)]
            # Add near-duplicate of mm0 (IoU > 0.9) and tiny box (2x2).
            many_major.append(box(major, id="near_dup", x=5.2, y=5.2, width=15, height=15))
            many_major.append(box(major, id="tiny", x=100, y=100, width=2, height=2))
            assert (await client.put(f"{path}/assets/{ids[0]}/annotation-set", headers=WRITE, json=payload(
                major, base_revision=1, annotations=many_major, status="labeled", split="train",
            ))).status_code == 200
            assert (await client.put(f"{path}/assets/{ids[1]}/annotation-set", headers=WRITE, json=payload(
                major, base_revision=1, annotations=[box(major, id="m2b", x=10, y=10, width=30, height=30)],
                status="labeled", split="train",
            ))).status_code == 200
            # Val has minor overlapping almost identically with major box (IoU = 1.0, different class).
            assert (await client.put(f"{path}/assets/{ids[2]}/annotation-set", headers=WRITE, json=payload(
                minor, base_revision=1, annotations=[
                    box(major, id="ov1", x=20, y=20, width=40, height=40),
                    box(minor, id="ov2", x=20, y=20, width=40, height=40),
                ], status="labeled", split="val",
            ))).status_code == 200

            imbalanced = (await client.get(f"{path}/quality")).json()
            assert imbalanced["ready"] is True  # warnings do not block export
            codes = {f["code"] for f in imbalanced["findings"]}
            assert {
                "class_imbalance", "unused_class", "class_absent_in_train",
                "tiny_box", "overlapping_different_classes", "near_duplicate_boxes",
            } <= codes
            assert imbalanced["summary"]["imbalanced_classes"] >= 3
            assert imbalanced["summary"]["inconsistent_annotations"] >= 3

    asyncio.run(run())


def test_imported_dataset_also_computes_perceptual_hashes_and_quality_checks(tmp_path):
    async def run():
        async with client_for(tmp_path) as client:
            stream = BytesIO()
            with ZipFile(stream, "w", compression=ZIP_DEFLATED) as archive:
                archive.writestr("data.yaml", "train: images/train\nval: images/val\nnames: ['Obj']\n")
                archive.writestr("images/train/a.png", pattern_image("bars"))
                archive.writestr("labels/train/a.txt", "0 0.5 0.5 0.4 0.4\n")
                archive.writestr("images/val/b.jpg", pattern_image("bars", suffix=".jpg"))
                archive.writestr("labels/val/b.txt", "")
            preview = await submit(client, "yolo", stream.getvalue(), name="İçe Aktarılan Kalite")
            assert preview.status_code == 200, preview.text
            created = await submit(client, "yolo", stream.getvalue(), preview.json()["token"], name="İçe Aktarılan Kalite")
            assert created.status_code == 201, created.text
            project_id = created.json()["id"]

            report = (await client.get(f"/api/v1/projects/{project_id}/quality")).json()
            codes = {f["code"] for f in report["findings"]}
            assert {"similar_images", "cross_split_leakage", "inconsistent_similar_labels"} <= codes
            assert report["summary"]["similar_pairs"] == 1
            assert report["summary"]["cross_split_leaks"] == 1

    asyncio.run(run())

import asyncio
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

from openlabel.api.annotations import MAX_ANNOTATION_BODY, MAX_ANNOTATIONS
from openlabel.storage import database
from test_stage2 import WRITE, client_for, image_bytes, project


async def setup(client, root: Path, count: int = 1):
    path = await project(client)
    project_id = path.rsplit("/", 1)[1]
    label = (await client.post(f"{path}/labels", headers=WRITE, json={"name": "Bitki"})).json()["id"]
    with database.write_transaction(root / "openlabel.sqlite3") as connection:
        connection.executemany(
            "INSERT INTO assets (id, project_id, original_name, media_path, content_digest, width, height) VALUES (?, ?, ?, ?, ?, ?, ?)",
            ((f"asset{i}", project_id, f"{i}.png", f"media/{project_id}-{i}.png", str(i), 640, 480) for i in range(count)),
        )
    return path, label


def box(label, **changes):
    return {"id": "box-id", "label_id": label, "x": 30.75, "y": 10.25, "width": 38.5, "height": 70.125, **changes}


def payload(label, **changes):
    return {"annotations": [box(label)], "status": "labeled", "split": "train", "base_revision": 0, **changes}


def test_save_annotation_set_and_persist_after_restart(tmp_path):
    async def run():
        async with client_for(tmp_path) as client:
            path, label = await setup(client, tmp_path)
            asset = f"{path}/assets/asset0"
            before = (await client.get(asset)).json()
            assert before["revision"] == 0 and before["annotations"] == []
            save = await client.put(f"{asset}/annotation-set", headers=WRITE, json=payload(label))
            assert save.status_code == 200, save.text
            expected = {**before, "revision": 1, "status": "labeled", "split": "train", "annotations": [box(label)]}
            assert save.json() == expected
            assert (await client.get(path)).json()["completed_count"] == 1
            assert (await client.get("/api/v1/projects")).json()[0]["image_count"] == 1
        async with client_for(tmp_path) as restarted:
            assert (await restarted.get(asset)).json() == expected

    asyncio.run(run())


@pytest.mark.parametrize("field,value", [
    ("x", -1), ("y", "2"), ("x", float("nan")), ("width", float("inf")),
    ("width", True), ("width", 0), ("height", -1), ("x", 639), ("y", 479),
])
def test_reject_invalid_box_coordinates(tmp_path, field, value):
    async def run():
        async with client_for(tmp_path) as client:
            path, label = await setup(client, tmp_path)
            asset = f"{path}/assets/asset0"
            data = payload(label, annotations=[box(label, **{field: value})])
            result = await client.put(f"{asset}/annotation-set", headers={**WRITE, "Content-Type": "application/json"}, content=json.dumps(data))
            assert result.status_code == 422, result.text
            assert result.json()["code"] in {"invalid_annotation_set", "box_out_of_bounds"}
            assert (await client.get(asset)).json()["revision"] == 0

    asyncio.run(run())


def test_status_split_class_isolation_and_payload_limits(tmp_path):
    async def run():
        async with client_for(tmp_path) as client:
            path, label = await setup(client, tmp_path, 2)
            other, other_label = await setup(client, tmp_path, 0)
            asset = f"{path}/assets/asset0"
            route = f"{asset}/annotation-set"
            malformed = [
                payload(label, annotations=[]), payload(label, status="negative"), payload(label, status="done"),
                payload(label, split="training"), payload(label, base_revision=True), payload(label, annotations=[box(label)] * 2),
                payload(label, annotations=[box(label, id=f"id-{i}") for i in range(MAX_ANNOTATIONS + 1)]),
            ]
            for invalid in malformed:
                result = await client.put(route, headers=WRITE, json=invalid)
                assert (result.status_code, result.json()) == (422, {"code": "invalid_annotation_set"})
            for invalid_label in [other_label, "missing"]:
                result = await client.put(route, headers=WRITE, json=payload(invalid_label))
                assert (result.status_code, result.json()) == (422, {"code": "invalid_annotation_label"})
            wrong_project = await client.put(f"{other}/assets/asset1/annotation-set", headers=WRITE, json=payload(label))
            assert wrong_project.status_code == 404
            assert (await client.get(f"{other}/assets/asset1")).status_code == 404
            oversized = await client.put(route, headers={**WRITE, "Content-Type": "application/json"}, content=b' ' * (MAX_ANNOTATION_BODY + 1))
            assert (oversized.status_code, oversized.json()) == (413, {"code": "annotation_body_limit"})
            for headers in [{}, {**WRITE, "Origin": "http://example.test"}, {"Origin": WRITE["Origin"]}]:
                assert (await client.put(route, headers=headers, json=payload(label))).status_code == 403
            assert (await client.put(route, headers={**WRITE, "Host": "external.example"}, json=payload(label))).status_code == 400
            assert (await client.put(route, headers=WRITE, content="{}")).status_code == 415
            saved = await client.put(route, headers=WRITE, json=payload(label, status="pending", split="test"))
            assert saved.status_code == 200 and saved.json()["annotations"] == [box(label)]
            negative = await client.put(route, headers=WRITE, json=payload(label, status="negative", annotations=[], base_revision=1))
            assert negative.status_code == 200 and negative.json()["annotations"] == []
            assert negative.json()["revision"] == 2 and negative.json()["status"] == "negative"
            assert (await client.delete(f"{path}/labels/{label}", headers=WRITE)).status_code == 204
            invalid = await client.put(route, headers=WRITE, json=payload(label, base_revision=2))
            assert (invalid.status_code, invalid.json()) == (422, {"code": "invalid_annotation_label"})

    asyncio.run(run())


def test_concurrent_revision_and_class_delete_are_atomic(tmp_path):
    async def run():
        async with client_for(tmp_path) as client:
            path, label = await setup(client, tmp_path, 2)
            route = f"{path}/assets/asset0/annotation-set"
            results = await asyncio.gather(*[client.put(route, headers=WRITE, json=payload(label, split=split)) for split in ["train", "val"]])
            assert sorted(response.status_code for response in results) == [200, 409]
            saved = next(response.json() for response in results if response.is_success)
            rejected = next(response.json() for response in results if not response.is_success)
            assert rejected == {"code": "revision_conflict"}
            assert (await client.get(f"{path}/assets/asset0")).json() == saved
            collision = await client.put(f"{path}/assets/asset1/annotation-set", headers=WRITE, json=payload(label))
            assert collision.json() == {"code": "annotation_id_in_use"}
            racing_label = (await client.post(f"{path}/labels", headers=WRITE, json={"name": "Silme yarışı"})).json()["id"]
            put, delete = await asyncio.gather(
                client.put(f"{path}/assets/asset1/annotation-set", headers=WRITE, json=payload(racing_label, annotations=[box(racing_label, id="race")])),
                client.delete(f"{path}/labels/{racing_label}", headers=WRITE),
            )
            assert (put.status_code, delete.status_code) in {(200, 409), (422, 204)}
            with database.connect(tmp_path / "openlabel.sqlite3") as connection:
                assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

    asyncio.run(run())


def test_replacement_rolls_back_annotations_status_split_and_revision(tmp_path):
    async def run():
        async with client_for(tmp_path) as client:
            path, label = await setup(client, tmp_path)
            asset = f"{path}/assets/asset0"
            route = f"{asset}/annotation-set"
            assert (await client.put(route, headers=WRITE, json=payload(label))).status_code == 200
            before = (await client.get(asset)).json()
            with database.connect(tmp_path / "openlabel.sqlite3") as connection:
                connection.execute("CREATE TRIGGER fail_after_replacement BEFORE UPDATE ON assets BEGIN SELECT RAISE(ABORT, 'synthetic'); END")
            result = await client.put(route, headers=WRITE, json=payload(label, annotations=[box(label, id="new")], base_revision=1, status="pending", split="val"))
            assert (result.status_code, result.json()) == (500, {"code": "database_error"})
            assert (await client.get(asset)).json() == before

    asyncio.run(run())


def test_navigation_crosses_pages_and_keeps_excluded_anchor(tmp_path):
    async def run():
        async with client_for(tmp_path) as client:
            path, label = await setup(client, tmp_path, 27)
            anchor = f"{path}/assets/asset3"
            assert (await client.get(f"{path}/assets?page=1")).json()["items"][-1]["id"] == "asset3"
            assert (await client.get(f"{path}/assets?page=2")).json()["items"][0]["id"] == "asset2"
            navigation = (await client.get(f"{anchor}/navigation?status=pending")).json()
            assert (navigation["previous_id"], navigation["next_id"]) == ("asset4", "asset2")
            assert (navigation["position"], navigation["total"], navigation["outside_filter"]) == (24, 27, False)
            assert len(navigation["items"]) <= 9
            assert (await client.put(f"{anchor}/annotation-set", headers=WRITE, json=payload(label))).status_code == 200
            updated = (await client.get(f"{anchor}/navigation?status=pending")).json()
            assert (updated["position"], updated["total"], updated["outside_filter"]) == (24, 27, True)
            assert updated["next_id"] == "asset2"

    asyncio.run(run())


def test_abrupt_stop_between_media_move_and_sqlite_commit(tmp_path, caplog):
    from openlabel.storage.media import inspect_media

    path = tmp_path / "openlabel.sqlite3"
    database.migrate(path)
    inspect_media(tmp_path, path)
    with database.write_transaction(path) as connection:
        connection.execute("INSERT INTO projects (id, name) VALUES (?, ?)", ("crash", "Crash test"))
    source = tmp_path / "local.png"
    source.write_bytes(image_bytes())
    code = """
from contextlib import contextmanager
from pathlib import Path
import os, sys
from openlabel.storage import media
from openlabel.storage.database import write_transaction
@contextmanager
def stop_before_commit(path):
    with write_transaction(path) as connection:
        yield connection
        os._exit(71)
media.write_transaction = stop_before_commit
root = Path(sys.argv[1])
with (root / 'local.png').open('rb') as source:
    media.store_image(root, root / 'openlabel.sqlite3', 'crash', 'local.png', source)
"""
    process = subprocess.run([sys.executable, "-c", code, str(tmp_path)], cwd=Path(__file__).resolve().parents[1], timeout=15)
    assert process.returncode == 71
    database.migrate(path)
    inspect_media(tmp_path, path)
    with database.connect(path) as connection:
        assert connection.execute("SELECT count(*) FROM assets").fetchone() == (0,)
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    assert source.is_file()
    assert len(list((tmp_path / "media").iterdir())) == len(list((tmp_path / "thumbnails").iterdir())) == 1
    assert "2 untracked entries" in caplog.text and "1 temporary entries" in caplog.text

import asyncio
import csv
from io import BytesIO, StringIO
import json
from zipfile import ZipFile

from test_quality_advanced import pattern_image
from test_stage2 import PROJECTS, WRITE, client_for, file


def test_image_classification_end_to_end_workflow(tmp_path):
    async def run():
        async with client_for(tmp_path) as client:
            created = await client.post(
                PROJECTS,
                headers=WRITE,
                json={"name": "Bitki Sınıflandırma", "task_type": "image_classification"},
            )
            assert created.status_code == 201, created.text
            proj = created.json()
            assert proj["task_type"] == "image_classification"
            path = f"{PROJECTS}/{proj['id']}"

            healthy = (await client.post(f"{path}/labels", headers=WRITE, json={"name": "Sağlıklı: Yaprak"})).json()["id"]
            diseased = (await client.post(f"{path}/labels", headers=WRITE, json={"name": "Hastalıklı"})).json()["id"]

            uploaded = await client.post(f"{path}/assets", headers=WRITE, files=[
                file("a.png", pattern_image("circle")),
                file("b.png", pattern_image("diagonal")),
                file("c.png", pattern_image("checker")),
                file("d.png", pattern_image("bars")),
                file("e.png", pattern_image("triangle")),
            ])
            ids = [row["asset_id"] for row in uploaded.json()]
            assert len(ids) == 5

            # Reject box annotations on classification project.
            bad_box = await client.put(f"{path}/assets/{ids[0]}/annotation-set", headers=WRITE, json={
                "annotations": [{"id": "b1", "label_id": healthy, "x": 1, "y": 1, "width": 10, "height": 10}],
                "status": "labeled", "split": "train", "base_revision": 0,
            })
            assert bad_box.status_code == 422

            # Assign classes and negative example.
            assert (await client.put(f"{path}/assets/{ids[0]}/annotation-set", headers=WRITE, json={
                "annotations": [], "classification_label_id": healthy, "status": "labeled", "split": "unassigned", "base_revision": 0,
            })).status_code == 200
            assert (await client.put(f"{path}/assets/{ids[1]}/annotation-set", headers=WRITE, json={
                "annotations": [], "classification_label_id": diseased, "status": "labeled", "split": "unassigned", "base_revision": 0,
            })).status_code == 200
            assert (await client.put(f"{path}/assets/{ids[2]}/annotation-set", headers=WRITE, json={
                "annotations": [], "classification_label_id": healthy, "status": "labeled", "split": "unassigned", "base_revision": 0,
            })).status_code == 200
            assert (await client.put(f"{path}/assets/{ids[3]}/annotation-set", headers=WRITE, json={
                "annotations": [], "classification_label_id": None, "status": "negative", "split": "unassigned", "base_revision": 0,
            })).status_code == 200
            # ids[4] remains pending.

            # Verify label in use cannot be deleted.
            in_use = await client.delete(f"{path}/labels/{healthy}", headers=WRITE)
            assert (in_use.status_code, in_use.json()) == (409, {"code": "label_in_use"})

            # Verify statistics.
            stats = (await client.get(f"{path}/statistics")).json()
            assert stats["task_type"] == "image_classification"
            assert stats["total_images"] == 5 and stats["labeled"] == 3 and stats["negative"] == 1 and stats["pending"] == 1
            assert stats["total_classifications"] == 3 and stats["total_boxes"] == 0
            assert {c["name"]: c["images"] for c in stats["classes"]} == {"Sağlıklı: Yaprak": 2, "Hastalıklı": 1}

            # Split dataset deterministically (75/25/0 on 4 eligible -> 3 train, 1 val).
            plan = (await client.post(f"{path}/splits", headers=WRITE, json={"train": 75, "val": 25, "test": 0, "seed": 42})).json()
            assert plan["counts"] == {"train": 3, "val": 1, "test": 0}
            applied = await client.post(f"{path}/splits", headers=WRITE, json={
                "action": "apply", "train": 75, "val": 25, "test": 0, "seed": 42, "token": plan["token"],
            })
            assert applied.status_code == 200

            # Preview export & reject incompatible detection format.
            preview = (await client.get(f"{path}/exports/preview")).json()
            assert preview["task_type"] == "image_classification"
            assert preview["formats"] == ["folder_cls", "csv_cls"]
            assert preview["ready"] is True and preview["images"] == 4 and preview["classified"] == 3 and preview["negative"] == 1

            wrong = await client.post(f"{path}/exports", headers=WRITE, json={"format": "yolo", "token": preview["token"]})
            assert (wrong.status_code, wrong.json()) == (422, {"code": "incompatible_export_format"})

            # Export ImageFolder / YOLO Classify ZIP.
            folder_zip = await client.post(f"{path}/exports", headers=WRITE, json={"format": "folder_cls", "token": preview["token"]})
            assert folder_zip.status_code == 200, folder_zip.text
            assert folder_zip.headers["content-disposition"] == 'attachment; filename="labelvion-folder_cls.zip"'
            with ZipFile(BytesIO(folder_zip.content)) as archive:
                assert archive.testzip() is None
                assert archive.read("classes.txt").decode("utf-8").splitlines() == ["Sağlıklı: Yaprak", "Hastalıklı"]
                manifest = json.loads(archive.read("manifest.json"))
                assert manifest["task_type"] == "image_classification"
                assert len(manifest["images"]) == 4
                # Sanitized folder name replaces ':' with '_'.
                healthy_folder = next(c["folder"] for c in manifest["classes"] if c["name"] == "Sağlıklı: Yaprak")
                assert ":" not in healthy_folder
                for entry in manifest["images"]:
                    assert entry["path"] in archive.namelist()

            # Export CSV + Images ZIP.
            csv_zip = await client.post(f"{path}/exports", headers=WRITE, json={"format": "csv_cls", "token": preview["token"]})
            assert csv_zip.status_code == 200, csv_zip.text
            with ZipFile(BytesIO(csv_zip.content)) as archive:
                assert archive.testzip() is None
                rows = list(csv.DictReader(StringIO(archive.read("labels.csv").decode("utf-8"))))
                assert len(rows) == 4
                for row in rows:
                    assert row["image_path"] in archive.namelist()
                assert sum(r["status"] == "negative" and r["class_name"] == "" for r in rows) == 1
                assert json.loads(archive.read("classes.json")) == [{"id": 0, "name": "Sağlıklı: Yaprak"}, {"id": 1, "name": "Hastalıklı"}]

    asyncio.run(run())


def test_migration_004_preserves_existing_detection_projects_and_fks(tmp_path):
    from labelvion.storage import database

    db_path = tmp_path / "legacy.sqlite3"
    # Build a legacy v1 database using only 001_initial.sql and populate existing data.
    with database.connect(db_path) as conn:
        conn.executescript((database.MIGRATIONS / "001_initial.sql").read_text(encoding="utf-8"))
        conn.execute("PRAGMA user_version = 1")
        conn.execute("INSERT INTO projects (id, name) VALUES ('p1', 'Eski Proje')")
        conn.execute("INSERT INTO labels (id, project_id, name, sort_order) VALUES ('l1', 'p1', 'Nesne', 0)")
        conn.execute(
            "INSERT INTO assets (id, project_id, original_name, media_path, content_digest, width, height, status, split, revision) "
            "VALUES ('a1', 'p1', 'x.png', 'media/a1.png', 'd1', 100, 100, 'labeled', 'train', 1)"
        )
        conn.execute("INSERT INTO annotations VALUES ('b1', 'p1', 'a1', 'l1', 5, 5, 20, 20)")

    # Migrate forward from v1 -> v4 and verify data + FK constraints remain intact.
    database.migrate(db_path)
    with database.connect(db_path, named_rows=True) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == database.DATABASE_VERSION
        assert conn.execute("SELECT name, task_type FROM projects WHERE id = 'p1'").fetchone()["name"] == "Eski Proje"
        assert conn.execute("SELECT count(*) FROM annotations WHERE project_id = 'p1'").fetchone()[0] == 1
        conn.execute("INSERT INTO projects (id, name, task_type) VALUES ('p2', 'Yeni', 'image_classification')")
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []

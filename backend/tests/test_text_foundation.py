import asyncio

from labelvion.storage import database
from test_stage2 import PROJECTS, WRITE, client_for


def test_text_project_types_and_task_isolation(tmp_path):
    async def run():
        async with client_for(tmp_path) as client:
            cls_res = await client.post(PROJECTS, headers=WRITE, json={"name": "Metin Sınıflandırma", "task_type": "text_classification"})
            assert cls_res.status_code == 201, cls_res.text
            cls_proj = cls_res.json()
            assert cls_proj["task_type"] == "text_classification"
            assert cls_proj["image_count"] == 0 and cls_proj["completed_count"] == 0

            span_res = await client.post(PROJECTS, headers=WRITE, json={"name": "NER Projesi", "task_type": "span_annotation"})
            assert span_res.status_code == 201, span_res.text
            span_proj = span_res.json()
            assert span_proj["task_type"] == "span_annotation"

            img_res = await client.post(PROJECTS, headers=WRITE, json={"name": "Görüntü Projesi"})
            assert img_res.status_code == 201
            img_proj = img_res.json()

            # Text endpoint accepts text projects and rejects image projects.
            assert (await client.get(f"{PROJECTS}/{cls_proj['id']}/texts")).status_code == 200
            assert (await client.get(f"{PROJECTS}/{span_proj['id']}/texts")).status_code == 200
            wrong = await client.get(f"{PROJECTS}/{img_proj['id']}/texts")
            assert (wrong.status_code, wrong.json()) == (422, {"code": "wrong_project_task_type"})

            # Statistics work on empty text projects.
            stats = (await client.get(f"{PROJECTS}/{cls_proj['id']}/statistics")).json()
            assert stats["task_type"] == "text_classification" and stats["total_items"] == 0

    asyncio.run(run())


def test_migration_005_preserves_existing_vision_projects_and_fks(tmp_path):
    db_path = tmp_path / "legacy_v4.sqlite3"
    with database.connect(db_path) as conn:
        for name in ("001_initial.sql", "002_perceptual_hash.sql", "003_polygon_annotations.sql", "004_image_classification.sql"):
            conn.executescript((database.MIGRATIONS / name).read_text(encoding="utf-8"))
        conn.execute("PRAGMA user_version = 4")
        conn.execute("INSERT INTO projects (id, name, task_type) VALUES ('p1', 'Tespit', 'object_detection')")
        conn.execute("INSERT INTO projects (id, name, task_type) VALUES ('p2', 'Sınıf', 'image_classification')")
        conn.execute("INSERT INTO labels (id, project_id, name, sort_order) VALUES ('l1', 'p1', 'Kutu', 0)")
        conn.execute("INSERT INTO labels (id, project_id, name, sort_order) VALUES ('l2', 'p2', 'Kedi', 0)")
        conn.execute(
            "INSERT INTO assets (id, project_id, original_name, media_path, content_digest, width, height, status, split, revision) "
            "VALUES ('a1', 'p1', 'x.png', 'media/a1.png', 'd1', 100, 100, 'labeled', 'train', 1)"
        )
        conn.execute(
            "INSERT INTO assets (id, project_id, original_name, media_path, content_digest, width, height, status, split, revision) "
            "VALUES ('a2', 'p2', 'y.png', 'media/a2.png', 'd2', 100, 100, 'labeled', 'train', 1)"
        )
        conn.execute("INSERT INTO annotations VALUES ('b1', 'p1', 'a1', 'l1', 5, 5, 20, 20)")
        conn.execute("INSERT INTO asset_classifications VALUES ('p2', 'a2', 'l2')")

    database.migrate(db_path)
    with database.connect(db_path, named_rows=True) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == database.DATABASE_VERSION
        assert conn.execute("SELECT count(*) FROM projects").fetchone()[0] == 2
        assert conn.execute("SELECT count(*) FROM annotations").fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM asset_classifications").fetchone()[0] == 1
        conn.execute("INSERT INTO projects (id, name, task_type) VALUES ('p3', 'Metin', 'text_classification')")
        conn.execute("INSERT INTO projects (id, name, task_type) VALUES ('p4', 'Span', 'span_annotation')")
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []

import sqlite3

import cv2
import httpx
import numpy as np
import pytest

from openlabel.main import create_app
from openlabel.storage import database


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
async def test_health_and_local_host_validation(tmp_path):
    data_directory = tmp_path / "Görüntü verisi"
    app = create_app(data_directory, tmp_path / "no-build")
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1"
    ) as client:
        response = await client.get("/api/v1/health")
        assert response.status_code == 200
        assert response.json() == {"status": "ok", "database": "ok"}
        invalid_host = await client.get("/api/v1/health", headers={"Host": "external.example"})
        assert invalid_host.status_code == 400
    assert (data_directory / "openlabel.sqlite3").is_file()


@pytest.mark.anyio
async def test_health_returns_503_for_an_incompatible_database(tmp_path):
    app = create_app(tmp_path)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1"
    ) as client:
        with database.connect(tmp_path / "openlabel.sqlite3") as connection:
            connection.execute("PRAGMA user_version = 0")
        response = await client.get("/api/v1/health")
        assert response.status_code == 503
        assert response.json() == {"status": "unavailable", "database": "unavailable"}


def test_migration_preserves_data_and_enforces_project_boundaries(tmp_path):
    path = tmp_path / "openlabel.sqlite3"
    database.migrate(path)
    with database.connect(path) as connection:
        connection.execute("INSERT INTO projects (id, name) VALUES ('one', 'Bir'), ('two', 'İki')")
        connection.execute("INSERT INTO labels (id, project_id, name, sort_order) VALUES ('label', 'two', 'Kutu', 0)")
        connection.execute(
            "INSERT INTO assets (id, project_id, original_name, media_path, content_digest, width, height, split) "
            "VALUES ('asset', 'one', 'image.png', 'asset.png', 'digest', 10, 10, 'test')"
        )
        assert connection.execute("PRAGMA foreign_keys").fetchone() == (1,)
        assert connection.execute("PRAGMA busy_timeout").fetchone() == (5000,)
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("INSERT INTO annotations VALUES ('box', 'one', 'asset', 'label', 0, 0, 1, 1)")

    database.migrate(path)
    with database.connect(path) as connection:
        assert connection.execute("PRAGMA user_version").fetchone() == (database.DATABASE_VERSION,)
        assert connection.execute("PRAGMA journal_mode").fetchone() == ("wal",)
        assert connection.execute("SELECT name FROM projects WHERE id = 'one'").fetchone() == ("Bir",)


def test_invalid_migration_rolls_back_schema_and_version(tmp_path, monkeypatch):
    path = tmp_path / "openlabel.sqlite3"
    (tmp_path / "001_invalid.sql").write_text("CREATE TABLE partial (id INTEGER);\nINVALID SQL;\n", encoding="utf-8")
    monkeypatch.setattr(database, "MIGRATIONS", tmp_path)
    monkeypatch.setattr(database, "DATABASE_VERSION", 1)

    with pytest.raises(sqlite3.OperationalError):
        database.migrate(path)

    with database.connect(path) as connection:
        assert connection.execute("PRAGMA user_version").fetchone() == (0,)
        assert connection.execute("SELECT name FROM sqlite_schema WHERE name = 'partial'").fetchone() is None


def test_newer_database_is_preserved(tmp_path):
    path = tmp_path / "openlabel.sqlite3"
    newer = database.DATABASE_VERSION + 1
    with database.connect(path) as connection:
        connection.execute(f"PRAGMA user_version = {newer}")
    with pytest.raises(RuntimeError, match="newer"):
        database.migrate(path)
    with database.connect(path) as connection:
        assert connection.execute("PRAGMA user_version").fetchone() == (newer,)


def test_synthetic_png_round_trip_with_opencv_and_numpy(tmp_path):
    image = np.zeros((4, 6, 4), dtype=np.uint8)
    image[1, 2] = [25, 50, 75, 127]
    encoded, buffer = cv2.imencode(".png", image)
    assert encoded
    target = tmp_path / "Örnek görüntü.png"
    target.write_bytes(buffer.tobytes())
    decoded = cv2.imdecode(np.frombuffer(target.read_bytes(), dtype=np.uint8), cv2.IMREAD_UNCHANGED)
    np.testing.assert_array_equal(decoded, image)

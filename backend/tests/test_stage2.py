import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
import sqlite3
from struct import pack
from threading import Barrier

import cv2
import httpx
import numpy as np
import pytest
from starlette.requests import Request

from labelvion.api import media as media_api
from labelvion.main import create_app
from labelvion.storage import database, media


ORIGIN = "http://127.0.0.1:8000"
WRITE = {"Origin": ORIGIN, "X-Labelvion-Client": "web"}
PROJECTS = "/api/v1/projects"


@asynccontextmanager
async def client_for(root: Path):
    app = create_app(root, root / "no-build")
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url=ORIGIN
    ) as client:
        yield client


async def project(client: httpx.AsyncClient, name: str = "Örnek Proje") -> str:
    result = await client.post(PROJECTS, headers=WRITE, json={"name": name})
    assert result.status_code == 201, result.text
    return f"{PROJECTS}/{result.json()['id']}"


def image_bytes(suffix: str = ".png", *, color: int = 50) -> bytes:
    image = np.zeros((18, 30, 4 if suffix == ".png" else 3), dtype=np.uint8)
    image[:, :15] = [color, 120, 230, 117] if suffix == ".png" else [color, 120, 230]
    encoded, buffer = cv2.imencode(suffix, image)
    assert encoded
    return buffer.tobytes()


def rotated_jpeg() -> bytes:
    # EXIF/TIFF IFD0 orientation tag 6 rotates the stored rectangle clockwise.
    tiff = b"II" + pack("<HIH", 42, 8, 1) + pack("<HHIHHI", 0x0112, 3, 1, 6, 0, 0)
    exif = b"Exif\0\0" + tiff
    original = image_bytes(".jpg")
    return original[:2] + b"\xff\xe1" + pack(">H", len(exif) + 2) + exif + original[2:]


def file(name: str, data: bytes) -> tuple[str, tuple[str, bytes, str]]:
    return "files", (name, data, "application/octet-stream")


def test_wal_runtime_and_migration_catalog(tmp_path, monkeypatch):
    database.verify_sqlite_runtime()
    migrations = tmp_path / "migrations"
    migrations.mkdir()
    monkeypatch.setattr(database, "MIGRATIONS", migrations)
    monkeypatch.setattr(database, "DATABASE_VERSION", 1)
    path = tmp_path / "catalog.sqlite3"
    with pytest.raises(RuntimeError, match="Missing migration for version 001"):
        database.migrate(path)
    first = migrations / "001_first.sql"
    first.write_text("CREATE TABLE data (id INTEGER);\n", encoding="utf-8")
    duplicate = migrations / "001_second.sql"
    duplicate.touch()
    with pytest.raises(RuntimeError, match="Multiple migrations for version 001"):
        database.migrate(path)
    duplicate.unlink()
    wrong = migrations / "x.sql"
    wrong.touch()
    with pytest.raises(RuntimeError, match="Invalid migration filename"):
        database.migrate(path)
    wrong.unlink()
    first.write_text("CREATE TABLE data (id INTEGER);\n-- release the transaction\nCOMMIT;\n", encoding="utf-8")
    with pytest.raises(sqlite3.OperationalError, match="Invalid migration 001_first.sql"):
        database.migrate(path)
    with database.connect(path) as connection:
        assert connection.execute("PRAGMA user_version").fetchone() == (0,)
        assert connection.execute("SELECT name FROM sqlite_schema WHERE name = 'data'").fetchone() is None


def test_writer_waits_and_transaction_rolls_back(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    path = tmp_path / "parallel.sqlite3"
    database.migrate(path)
    started = Event()

    def try_write():
        started.set()
        with database.write_transaction(path) as connection:
            connection.execute("INSERT INTO projects (id, name) VALUES (?, ?)", ("later", "Second"))

    with ThreadPoolExecutor() as pool:
        with pytest.raises(ValueError, match="roll back"):
            with database.write_transaction(path) as connection:
                connection.execute("INSERT INTO projects (id, name) VALUES (?, ?)", ("first", "First"))
                result = pool.submit(try_write)
                assert started.wait(timeout=3)
                assert not result.done()
                raise ValueError("roll back")
        result.result(timeout=6)
    with database.connect(path) as connection:
        assert connection.execute("SELECT id FROM projects").fetchall() == [("later",)]
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_project_and_label_validation_security_and_restart(tmp_path):
    async def run():
        async with client_for(tmp_path) as client:
            for headers in ({}, {**WRITE, "Origin": "http://example.test"}, {"Origin": ORIGIN}):
                result = await client.post(PROJECTS, headers=headers, json={"name": "Denied"})
                assert (result.status_code, result.json()) == (403, {"code": "write_forbidden"})
                assert "access-control-allow-origin" not in result.headers
            for name in ("  ", "x" * 121, "abc\x00"):
                result = await client.post(PROJECTS, headers=WRITE, json={"name": name})
                assert (result.status_code, result.json()) == (422, {"code": "invalid_name"})
            one, two = await project(client), await project(client, "Başka proje")
            assert one != two
            assert len((await client.get(PROJECTS)).json()) == 2
            assert (await client.delete(one, headers=WRITE)).status_code == 405
            first = (await client.post(f"{one}/labels", headers=WRITE, json={"name": "Defne"})).json()
            duplicate = await client.post(f"{one}/labels", headers=WRITE, json={"name": "  DEFNE "})
            assert (duplicate.status_code, duplicate.json()) == (409, {"code": "duplicate_label"})
            assert (await client.post(f"{two}/labels", headers=WRITE, json={"name": "Defne"})).status_code == 201
            other = await client.patch(f"{two}/labels/{first['id']}", headers=WRITE, json={"name": "Invalid"})
            assert other.status_code == 404
            rename = await client.patch(f"{one}/labels/{first['id']}", headers=WRITE, json={"name": "Ada"})
            assert rename.json() == {**first, "name": "Ada"}
            results = await asyncio.gather(*[
                client.post(f"{one}/labels", headers=WRITE, json={"name": name})
                for name in ["Çiçek", "Çiçek", "Yaprak", "Dal"]
            ])
            assert sorted(result.status_code for result in results) == [201, 201, 201, 409]
            labels = (await client.get(f"{one}/labels")).json()
            assert [label["sort_order"] for label in labels] == [0, 1, 2, 3]
            unused = next(label for label in labels if label['name'] == "Dal")
            assert (await client.delete(f"{one}/labels/{unused['id']}", headers=WRITE)).status_code == 204
            project_id = one.rsplit("/", 1)[-1]
            with database.write_transaction(tmp_path / "openlabel.sqlite3") as connection:
                connection.execute(
                    "INSERT INTO assets (id,project_id,original_name,media_path,content_digest,width,height) VALUES (?,?,?,?,?,?,?)",
                    ("asset", project_id, "test.png", "media/asset.png", "test", 3, 3),
                )
                connection.execute("INSERT INTO annotations VALUES ('annotation', ?, 'asset', ?, 0, 0, 1, 1)", (project_id, first['id']))
            used = await client.delete(f"{one}/labels/{first['id']}", headers=WRITE)
            assert (used.status_code, used.json()) == (409, {"code": "label_in_use"})
        async with client_for(tmp_path) as restarted:
            assert (await restarted.get(one)).json()["name"] == "Örnek Proje"
            assert (await restarted.get(f"{one}/labels")).json() == [label for label in labels if label != unused]

    asyncio.run(run())


def test_media_upload_orientation_pixels_filters_and_isolation(tmp_path):
    async def run():
        async with client_for(tmp_path) as client:
            one, two = await project(client), await project(client, "Other")
            png = image_bytes()
            jpeg = rotated_jpeg()
            oversized_pixels = png[:16] + pack(">II", 10_000, 5000) + png[24:]
            response = await client.post(f"{one}/assets", headers=WRITE, files=[
                file("ışıklı örnek.png", png), file("Dönük.JPEG", jpeg), file("bozuk.png", b"missing"),
                file("sahte.jpg", png), file("piksel.png", oversized_pixels), file("uzantı.gif", png),
                file(r"C:\user\kopya.png", png), file("büyük.png", b"x" * (media.MAX_FILE_BYTES + 1)),
            ])
            assert response.status_code == 200, response.text
            rows = response.json()
            assert [item["error"] for item in rows] == [None, None, "invalid_image", "invalid_image", "pixel_limit", "unsupported_image", "duplicate_image", "file_limit"]
            assert rows[6]["name"] == "kopya.png"
            png_id, jpeg_id = (item["asset_id"] for item in rows[:2])
            page = (await client.get(f"{one}/assets?page_size=1&status=pending&split=unassigned")).json()
            assert page["total"] == 2 and len(page["items"]) == 1
            assert (await client.get(f"{one}/assets?split=test")).json()["items"] == []
            assert (await client.get(f"{two}/assets/{png_id}")).status_code == 404
            assert (await client.get(f"{two}/assets/{png_id}/media")).status_code == 404
            image = await client.get(f"{one}/assets/{png_id}/media?thumbnail=true")
            pixels = cv2.imdecode(np.frombuffer(image.content, np.uint8), cv2.IMREAD_UNCHANGED)
            assert pixels.shape == (18, 30, 4) and pixels[0, 0, 3] == 117
            jpeg_asset = (await client.get(f"{one}/assets/{jpeg_id}")).json()
            assert (jpeg_asset["width"], jpeg_asset["height"]) == (18, 30)
            rotated = await client.get(f"{one}/assets/{jpeg_id}/media")
            assert b"Exif\0\0" not in rotated.content
            assert cv2.imdecode(np.frombuffer(rotated.content, np.uint8), cv2.IMREAD_COLOR).shape[:2] == (30, 18)
            assert (await client.post(f"{two}/assets", headers=WRITE, files=[file("same.png", png)])).json()[0]["error"] is None

    asyncio.run(run())


def test_simultaneous_identical_uploads_and_metadata_compensation(tmp_path, monkeypatch):
    async def run():
        async with client_for(tmp_path) as client:
            path = await project(client)
            original_prepare = media.prepare_image
            barrier = Barrier(2, timeout=5)

            def simultaneous_prepare(*args):
                barrier.wait()
                return original_prepare(*args)

            with monkeypatch.context() as scoped:
                scoped.setattr(media, "prepare_image", simultaneous_prepare)
                responses = await asyncio.gather(*[
                    client.post(f"{path}/assets", headers=WRITE, files=[file(name, image_bytes())])
                    for name in ["a.png", "b.png"]
                ])
            assert sorted(response.json()[0]["error"] or "" for response in responses) == ["", "duplicate_image"]
            db = tmp_path / "openlabel.sqlite3"
            with database.connect(db) as connection:
                connection.execute("CREATE TRIGGER test_failure BEFORE INSERT ON assets BEGIN SELECT RAISE(ABORT, 'synthetic'); END")
            failed = await client.post(f"{path}/assets", headers=WRITE, files=[file("fail.png", image_bytes(color=100))])
            assert failed.json()[0]["error"] == "image_save_failed"
            for directory, count in [("media", 1), ("thumbnails", 1), ("tmp", 0)]:
                assert len(list((tmp_path / directory).iterdir())) == count
            assert (await client.get(f"{path}/assets")).json()["total"] == 1

    asyncio.run(run())


def test_interrupted_and_oversize_request_dont_store_partial_files(tmp_path, monkeypatch):
    async def run():
        async with client_for(tmp_path) as client:
            path = await project(client)

            async def send_no_length():
                yield b"x" * 50
                yield b"y" * 50

            monkeypatch.setattr(media_api, "MAX_BODY_BYTES", 80)
            response = await client.post(f"{path}/assets", headers={**WRITE, "Content-Type": "multipart/form-data; boundary=test"}, content=send_no_length())
            assert (response.status_code, response.json()) == (413, {"code": "body_limit"})
            monkeypatch.setattr(media_api, "MAX_BODY_BYTES", 100_000)
            too_many = await client.post(f"{path}/assets", headers=WRITE, files=[file(f"{i}.png", b"x") for i in range(21)])
            assert (too_many.status_code, too_many.json()) == (400, {"code": "invalid_multipart"})
            partial = b'--test\r\nContent-Disposition: form-data; name="files"; filename="a.png"\r\n\r\nx\r\n--test\r\n'
            truncated = await client.post(f"{path}/assets", headers={**WRITE, "Content-Type": "multipart/form-data; boundary=test"}, content=partial)
            assert (truncated.status_code, truncated.json()) == (400, {"code": "invalid_multipart"})

            events = iter([{"type": "http.request", "body": partial, "more_body": True}, {"type": "http.disconnect"}])

            async def receive():
                return next(events)

            request = Request({"type": "http", "headers": [(b"content-type", b"multipart/form-data; boundary=test")]}, receive)
            with pytest.raises(media_api.ApiError, match="upload_interrupted"):
                await media_api.parse_upload(request)
            assert (await client.get(f"{path}/assets")).json()["total"] == 0
        async with client_for(tmp_path) as restarted:
            assert (await restarted.get(f"{path}/assets")).json()["total"] == 0
            assert not list((tmp_path / "media").iterdir())

    asyncio.run(run())


def test_restart_reports_missing_and_untracked_media_without_deleting(tmp_path, caplog):
    async def run():
        async with client_for(tmp_path) as client:
            path = await project(client)
            result = await client.post(f"{path}/assets", headers=WRITE, files=[file("source.png", image_bytes())])
            asset_id = result.json()[0]["asset_id"]
        (tmp_path / "media" / f"{asset_id}.png").unlink()
        unknown = tmp_path / "media" / "user-owned.png"
        unknown.write_bytes(image_bytes())
        leftover = tmp_path / "tmp" / "import-interrupted"
        leftover.mkdir()
        async with client_for(tmp_path) as client:
            missing = await client.get(f"{path}/assets/{asset_id}/media")
            assert (missing.status_code, missing.json()) == (404, {"code": "media_missing"})
            with database.connect(tmp_path / "openlabel.sqlite3") as connection:
                connection.execute("UPDATE assets SET media_path=? WHERE id=?", (r"media\..\user-owned.png", asset_id))
            assert (await client.get(f"{path}/assets/{asset_id}/media")).json() == {"code": "media_missing"}
        assert unknown.is_file() and leftover.is_dir()
        assert "1 missing images" in caplog.text and "1 untracked entries" in caplog.text and "1 temporary entries" in caplog.text

    asyncio.run(run())

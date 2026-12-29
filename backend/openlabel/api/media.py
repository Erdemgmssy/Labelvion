from collections.abc import AsyncIterator
from pathlib import Path
import sqlite3
from tempfile import SpooledTemporaryFile
from typing import Literal

from anyio import Semaphore
import cv2
from fastapi import APIRouter, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel
from python_multipart.exceptions import MultipartParseError
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import FormData, UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser
from starlette.requests import ClientDisconnect

from openlabel.api.errors import ApiError
from openlabel.api.projects import project_row
from openlabel.storage.database import connect
from openlabel.storage.media import display_name, media_file, store_image


MAX_BODY_BYTES = 100 * 1024 * 1024
MAX_FILES = 20
CHUNK_BYTES = 64 * 1024
AssetStatus = Literal["pending", "labeled", "negative"]
AssetSplit = Literal["unassigned", "train", "val", "test"]


class Asset(BaseModel):
    id: str
    original_name: str
    width: int
    height: int
    status: AssetStatus
    split: AssetSplit
    revision: int


class AssetPage(BaseModel):
    items: list[Asset]
    page: int
    page_size: int
    total: int


class UploadResult(BaseModel):
    name: str
    asset_id: str | None = None
    error: str | None = None


class CompleteMultipartParser(MultiPartParser):
    complete = False

    def on_end(self) -> None:
        super().on_end()
        self.complete = True


def require_project(database_path: Path, project_id: str) -> None:
    with connect(database_path, read_only=True) as connection:
        project_row(connection, project_id)


def asset_row(connection: sqlite3.Connection, project_id: str, asset_id: str) -> sqlite3.Row:
    row = connection.execute("SELECT * FROM assets WHERE project_id = ? AND id = ?", (project_id, asset_id)).fetchone()
    if row is None:
        raise ApiError(404, "asset_not_found")
    return row


async def parse_upload(request: Request) -> FormData:
    if request.headers.get("content-type", "").partition(";")[0].strip().lower() != "multipart/form-data":
        raise ApiError(415, "multipart_required")

    # Verify the actual body before passing any bytes to the multipart parser.
    with SpooledTemporaryFile(max_size=1024 * 1024) as spool:
        total = 0
        try:
            async for chunk in request.stream():
                total += len(chunk)
                if total > MAX_BODY_BYTES:
                    raise ApiError(413, "body_limit")
                await run_in_threadpool(spool.write, chunk)
        except ClientDisconnect as error:
            raise ApiError(400, "upload_interrupted") from error
        await run_in_threadpool(spool.seek, 0)

        async def chunks() -> AsyncIterator[bytes]:
            while chunk := await run_in_threadpool(spool.read, CHUNK_BYTES):
                yield chunk
            yield b""

        parser = CompleteMultipartParser(request.headers, chunks(), max_files=MAX_FILES, max_fields=0)
        try:
            form = await parser.parse()
        except (MultiPartException, MultipartParseError) as error:
            raise ApiError(400, "invalid_multipart") from error
        if not parser.complete:
            await form.close()
            raise ApiError(400, "invalid_multipart")
        return form


def media_router(root: Path, database_path: Path) -> APIRouter:
    router = APIRouter(prefix="/api/v1/projects/{project_id}/assets")
    upload_slots = Semaphore(2)

    @router.get("")
    def list_assets(
        project_id: str,
        status: AssetStatus | None = None,
        split: AssetSplit | None = None,
        page: int = Query(1, ge=1, le=1_000_000),
        page_size: int = Query(24, ge=1, le=100),
    ) -> AssetPage:
        filters = ["project_id = ?"]
        values: list[str] = [project_id]
        if status is not None:
            filters.append("status = ?")
            values.append(status)
        if split is not None:
            filters.append("split = ?")
            values.append(split)
        where = " AND ".join(filters)
        with connect(database_path, read_only=True, named_rows=True) as connection:
            connection.execute("BEGIN")
            project_row(connection, project_id)
            total = connection.execute(f"SELECT count(*) FROM assets WHERE {where}", values).fetchone()[0]
            rows = connection.execute(
                f"SELECT * FROM assets WHERE {where} ORDER BY rowid DESC LIMIT ? OFFSET ?",
                (*values, page_size, (page - 1) * page_size),
            )
            return AssetPage(items=[Asset(**dict(row)) for row in rows], page=page, page_size=page_size, total=total)

    @router.get("/{asset_id}")
    def get_asset(project_id: str, asset_id: str) -> Asset:
        with connect(database_path, read_only=True, named_rows=True) as connection:
            return Asset(**dict(asset_row(connection, project_id, asset_id)))

    @router.get("/{asset_id}/media")
    def get_media(project_id: str, asset_id: str, thumbnail: bool = False) -> FileResponse:
        with connect(database_path, read_only=True, named_rows=True) as connection:
            asset = asset_row(connection, project_id, asset_id)
        path = media_file(root, asset["id"], asset["media_path"], thumbnail=thumbnail)
        if not path.is_file():
            raise ApiError(404, "media_missing")
        return FileResponse(
            path, media_type="image/png" if path.suffix == ".png" else "image/jpeg",
            headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-cache"},
        )

    @router.post("")
    async def upload_assets(project_id: str, request: Request) -> list[UploadResult]:
        await run_in_threadpool(require_project, database_path, project_id)
        async with upload_slots:
            form = await parse_upload(request)
            try:
                parts = form.multi_items()
                if not parts or any(key != "files" or not isinstance(item, UploadFile) for key, item in parts):
                    raise ApiError(400, "invalid_multipart")
                results = []
                for _key, item in parts:
                    name = display_name(item.filename or "")
                    try:
                        asset_id = await run_in_threadpool(store_image, root, database_path, project_id, name, item.file)
                    except ApiError as error:
                        results.append(UploadResult(name=name, error=error.code))
                    except (OSError, sqlite3.Error, cv2.error):
                        results.append(UploadResult(name=name, error="image_save_failed"))
                    else:
                        results.append(UploadResult(name=name, asset_id=asset_id))
                return results
            finally:
                await form.close()

    return router

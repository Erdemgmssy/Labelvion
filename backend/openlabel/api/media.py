from collections.abc import AsyncIterator
from pathlib import Path
import sqlite3
from tempfile import SpooledTemporaryFile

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

from openlabel.api.annotations import (
    Annotation, AssetSplit, AssetStatus, annotation_payload, annotation_request_schema, get_asset_row, read_annotations,
    read_classification, save_annotation_set,
)
from openlabel.api.errors import ApiError
from openlabel.api.projects import project_row
from openlabel.storage.database import connect
from openlabel.storage.media import display_name, media_file, store_image


MAX_BODY_BYTES = 100 * 1024 * 1024
MAX_FILES = 20
CHUNK_BYTES = 64 * 1024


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


class AssetDetail(Asset):
    annotations: list[Annotation]
    classification_label_id: str | None = None


class AssetNavigation(BaseModel):
    items: list[Asset]
    position: int
    total: int
    previous_id: str | None
    next_id: str | None
    outside_filter: bool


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


def asset_filter(
    project_id: str,
    status: AssetStatus | None,
    split: AssetSplit | None,
    label_id: str | None = None,
) -> tuple[str, list[str]]:
    clauses = ["project_id = ?"]
    values = [project_id]
    if status is not None:
        clauses.append("status = ?")
        values.append(status)
    if split is not None:
        clauses.append("split = ?")
        values.append(split)
    if label_id is not None:
        clauses.append(
            "(EXISTS (SELECT 1 FROM annotations an WHERE an.project_id = assets.project_id AND an.asset_id = assets.id AND an.label_id = ?)"
            " OR EXISTS (SELECT 1 FROM asset_classifications ac WHERE ac.project_id = assets.project_id AND ac.asset_id = assets.id AND ac.label_id = ?))"
        )
        values.extend([label_id, label_id])
    return " AND ".join(clauses), values


async def parse_upload(
    request: Request, *, max_files: int | None = None, max_fields: int = 0, max_body: int | None = None,
) -> FormData:
    if request.headers.get("content-type", "").partition(";")[0].strip().lower() != "multipart/form-data":
        raise ApiError(415, "multipart_required")

    body_limit = MAX_BODY_BYTES if max_body is None else max_body
    # Verify the actual body before passing any bytes to the multipart parser.
    with SpooledTemporaryFile(max_size=1024 * 1024) as spool:
        total = 0
        try:
            async for chunk in request.stream():
                total += len(chunk)
                if total > body_limit:
                    raise ApiError(413, "body_limit")
                await run_in_threadpool(spool.write, chunk)
        except ClientDisconnect as error:
            raise ApiError(400, "upload_interrupted") from error
        await run_in_threadpool(spool.seek, 0)

        async def chunks() -> AsyncIterator[bytes]:
            while chunk := await run_in_threadpool(spool.read, CHUNK_BYTES):
                yield chunk
            yield b""

        parser = CompleteMultipartParser(request.headers, chunks(), max_files=MAX_FILES if max_files is None else max_files,
                                         max_fields=max_fields)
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
        label_id: str | None = None,
        page: int = Query(1, ge=1, le=1_000_000),
        page_size: int = Query(24, ge=1, le=100),
    ) -> AssetPage:
        where, values = asset_filter(project_id, status, split, label_id)
        with connect(database_path, read_only=True, named_rows=True) as connection:
            connection.execute("BEGIN")
            project_row(connection, project_id)
            total = connection.execute(f"SELECT count(*) FROM assets WHERE {where}", values).fetchone()[0]
            rows = connection.execute(
                f"SELECT * FROM assets WHERE {where} ORDER BY rowid DESC LIMIT ? OFFSET ?",
                (*values, page_size, (page - 1) * page_size),
            )
            return AssetPage(items=[Asset(**dict(row)) for row in rows], page=page, page_size=page_size, total=total)

    @router.get("/{asset_id}", response_model=AssetDetail, response_model_exclude_none=True)
    def get_asset(project_id: str, asset_id: str) -> AssetDetail:
        with connect(database_path, read_only=True, named_rows=True) as connection:
            connection.execute("BEGIN")
            asset = get_asset_row(connection, project_id, asset_id)
            return AssetDetail(
                **dict(asset),
                annotations=read_annotations(connection, project_id, asset_id),
                classification_label_id=read_classification(connection, project_id, asset_id),
            )

    @router.put(
        "/{asset_id}/annotation-set",
        response_model=AssetDetail,
        response_model_exclude_none=True,
        openapi_extra=annotation_request_schema(),
    )
    async def put_annotations(project_id: str, asset_id: str, request: Request) -> AssetDetail:
        data = await annotation_payload(request)
        saved = await run_in_threadpool(save_annotation_set, database_path, project_id, asset_id, data)
        return AssetDetail(**saved)

    @router.get("/{asset_id}/navigation")
    def navigation(
        project_id: str,
        asset_id: str,
        status: AssetStatus | None = None,
        split: AssetSplit | None = None,
        label_id: str | None = None,
    ) -> AssetNavigation:
        where, values = asset_filter(project_id, status, split, label_id)
        with connect(database_path, read_only=True, named_rows=True) as connection:
            connection.execute("BEGIN")
            anchor = connection.execute("SELECT rowid AS sequence, * FROM assets WHERE project_id = ? AND id = ?", (project_id, asset_id)).fetchone()
            if anchor is None:
                raise ApiError(404, "asset_not_found")
            sequence = anchor["sequence"]
            newer = connection.execute(f"SELECT * FROM assets WHERE {where} AND rowid > ? ORDER BY rowid ASC LIMIT 4", (*values, sequence)).fetchall()
            older = connection.execute(f"SELECT * FROM assets WHERE {where} AND rowid < ? ORDER BY rowid DESC LIMIT 4", (*values, sequence)).fetchall()
            before = connection.execute(f"SELECT count(*) FROM assets WHERE {where} AND rowid > ?", (*values, sequence)).fetchone()[0]
            label_match = True
            if label_id is not None:
                label_match = connection.execute(
                    "SELECT 1 FROM assets WHERE project_id = ? AND id = ? AND ("
                    "EXISTS (SELECT 1 FROM annotations an WHERE an.project_id = assets.project_id AND an.asset_id = assets.id AND an.label_id = ?)"
                    " OR EXISTS (SELECT 1 FROM asset_classifications ac WHERE ac.project_id = assets.project_id AND ac.asset_id = assets.id AND ac.label_id = ?))",
                    (project_id, asset_id, label_id, label_id),
                ).fetchone() is not None
            outside = (
                (status is not None and anchor["status"] != status)
                or (split is not None and anchor["split"] != split)
                or not label_match
            )
            total = connection.execute(f"SELECT count(*) FROM assets WHERE {where}", values).fetchone()[0] + int(outside)
            return AssetNavigation(
                items=[Asset(**dict(row)) for row in [*reversed(newer), anchor, *older]],
                position=before + 1, total=total, outside_filter=outside,
                previous_id=newer[0]["id"] if newer else None, next_id=older[0]["id"] if older else None,
            )

    @router.get("/{asset_id}/media")
    def get_media(project_id: str, asset_id: str, thumbnail: bool = False) -> FileResponse:
        with connect(database_path, read_only=True, named_rows=True) as connection:
            asset = get_asset_row(connection, project_id, asset_id)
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

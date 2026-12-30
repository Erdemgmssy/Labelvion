from pathlib import Path
import sqlite3
from typing import Annotated

from anyio import Semaphore
from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.requests import ClientDisconnect

from openlabel.api.annotations import AssetSplit, AssetStatus, Identifier, MAX_ANNOTATION_BODY, MAX_ANNOTATIONS, MAX_REVISION
from openlabel.api.errors import ApiError
from openlabel.api.media import parse_upload
from openlabel.api.projects import is_text_task, project_row
from openlabel.importers.text import (
    MAX_TEXT_BODY_BYTES, MAX_TEXT_FILE_BYTES, MAX_TEXT_FILES, TXT_MODES, TxtMode,
    prepare_text_uploads, store_prepared_texts,
)
from openlabel.storage.database import connect, write_transaction


PREVIEW_CHARS = 180


class TextSpan(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    id: Identifier
    label_id: Identifier
    start: Annotated[int, Field(ge=0)]
    end: Annotated[int, Field(gt=0)]

    @model_validator(mode="after")
    def validate_range(self):
        if self.end <= self.start:
            raise ValueError("Span end must be greater than start.")
        return self


class TextItemSummary(BaseModel):
    id: str
    original_name: str
    source_row: int | None = None
    preview: str
    char_count: int
    status: AssetStatus
    split: AssetSplit
    revision: int
    classification_label_id: str | None = None
    span_count: int = 0


class TextItemPage(BaseModel):
    items: list[TextItemSummary]
    page: int
    page_size: int
    total: int


class TextItemDetail(BaseModel):
    id: str
    original_name: str
    source_row: int | None = None
    content: str
    char_count: int
    status: AssetStatus
    split: AssetSplit
    revision: int
    classification_label_id: str | None = None
    spans: list[TextSpan] = Field(default_factory=list)


class TextNavigation(BaseModel):
    items: list[TextItemSummary]
    position: int
    total: int
    previous_id: str | None
    next_id: str | None
    outside_filter: bool


class TextAnnotationSet(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    classification_label_id: Identifier | None = None
    spans: list[TextSpan] = Field(default_factory=list, max_length=MAX_ANNOTATIONS)
    status: AssetStatus
    split: AssetSplit
    base_revision: int = Field(ge=0, le=MAX_REVISION)

    @model_validator(mode="after")
    def validate_set(self):
        if len({span.id for span in self.spans}) != len(self.spans):
            raise ValueError("Span IDs must be unique.")
        if self.spans and self.classification_label_id is not None:
            raise ValueError("Cannot mix spans and text classification label.")
        if self.status == "labeled" and not self.spans and self.classification_label_id is None:
            raise ValueError("A labeled text requires a class or at least one span.")
        if self.status == "negative" and (self.spans or self.classification_label_id is not None):
            raise ValueError("A negative text cannot have a class or spans.")
        return self


def require_text_project(connection: sqlite3.Connection, project_id: str) -> sqlite3.Row:
    project = project_row(connection, project_id)
    if not is_text_task(project["task_type"]):
        raise ApiError(422, "wrong_project_task_type")
    return project


def get_text_row(connection: sqlite3.Connection, project_id: str, text_id: str) -> sqlite3.Row:
    row = connection.execute(
        "SELECT * FROM text_items WHERE project_id = ? AND id = ?", (project_id, text_id)
    ).fetchone()
    if row is None:
        raise ApiError(404, "text_not_found")
    return row


def text_filter(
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
            "(EXISTS (SELECT 1 FROM text_classifications tc WHERE tc.project_id = text_items.project_id AND tc.text_id = text_items.id AND tc.label_id = ?)"
            " OR EXISTS (SELECT 1 FROM text_spans ts WHERE ts.project_id = text_items.project_id AND ts.text_id = text_items.id AND ts.label_id = ?))"
        )
        values.extend([label_id, label_id])
    return " AND ".join(clauses), values


def summarize_row(connection: sqlite3.Connection, row: sqlite3.Row) -> TextItemSummary:
    content: str = row["content"]
    preview = content if len(content) <= PREVIEW_CHARS else content[:PREVIEW_CHARS] + "…"
    cls = connection.execute(
        "SELECT label_id FROM text_classifications WHERE project_id = ? AND text_id = ? ORDER BY rowid LIMIT 1",
        (row["project_id"], row["id"]),
    ).fetchone()
    span_count = connection.execute(
        "SELECT count(*) FROM text_spans WHERE project_id = ? AND text_id = ?",
        (row["project_id"], row["id"]),
    ).fetchone()[0]
    return TextItemSummary(
        id=row["id"],
        original_name=row["original_name"],
        source_row=row["source_row"],
        preview=preview,
        char_count=row["char_count"],
        status=row["status"],
        split=row["split"],
        revision=row["revision"],
        classification_label_id=cls["label_id"] if cls is not None else None,
        span_count=span_count,
    )


def read_text_detail(connection: sqlite3.Connection, project_id: str, text_id: str) -> TextItemDetail:
    row = get_text_row(connection, project_id, text_id)
    cls = connection.execute(
        "SELECT label_id FROM text_classifications WHERE project_id = ? AND text_id = ? ORDER BY rowid LIMIT 1",
        (project_id, text_id),
    ).fetchone()
    span_rows = connection.execute(
        """SELECT id, label_id, start_offset AS start, end_offset AS end
           FROM text_spans WHERE project_id = ? AND text_id = ?
           ORDER BY start_offset, end_offset, rowid""",
        (project_id, text_id),
    )
    return TextItemDetail(
        id=row["id"],
        original_name=row["original_name"],
        source_row=row["source_row"],
        content=row["content"],
        char_count=row["char_count"],
        status=row["status"],
        split=row["split"],
        revision=row["revision"],
        classification_label_id=cls["label_id"] if cls is not None else None,
        spans=[TextSpan(**dict(span)) for span in span_rows],
    )


async def parse_text_annotation_payload(request: Request) -> TextAnnotationSet:
    if request.headers.get("content-type", "").partition(";")[0].strip().lower() != "application/json":
        raise ApiError(415, "json_required")
    payload = bytearray()
    try:
        async for chunk in request.stream():
            if len(payload) + len(chunk) > MAX_ANNOTATION_BODY:
                raise ApiError(413, "annotation_body_limit")
            payload.extend(chunk)
    except ClientDisconnect as error:
        raise ApiError(400, "request_interrupted") from error
    try:
        return TextAnnotationSet.model_validate_json(payload)
    except ValidationError as error:
        raise ApiError(422, "invalid_annotation_set") from error


def apply_text_annotation_set(
    connection: sqlite3.Connection,
    project_id: str,
    text_id: str,
    data: TextAnnotationSet,
) -> TextItemDetail:
    """Apply a text annotation set within a caller-owned write transaction."""
    project = require_text_project(connection, project_id)
    task_type = project["task_type"]
    item = get_text_row(connection, project_id, text_id)
    if item["revision"] != data.base_revision:
        raise ApiError(409, "revision_conflict")
    if item["revision"] >= MAX_REVISION:
        raise ApiError(409, "revision_limit")

    valid_labels = {row[0] for row in connection.execute("SELECT id FROM labels WHERE project_id = ?", (project_id,))}
    if task_type == "text_classification":
        if data.spans:
            raise ApiError(422, "invalid_annotation_set")
        if data.status == "labeled" and data.classification_label_id is None:
            raise ApiError(422, "invalid_annotation_set")
        if data.classification_label_id is not None and data.classification_label_id not in valid_labels:
            raise ApiError(422, "invalid_annotation_label")
        connection.execute("DELETE FROM text_classifications WHERE project_id = ? AND text_id = ?", (project_id, text_id))
        if data.classification_label_id is not None:
            connection.execute(
                "INSERT INTO text_classifications (project_id, text_id, label_id) VALUES (?, ?, ?)",
                (project_id, text_id, data.classification_label_id),
            )
    else:
        if data.classification_label_id is not None:
            raise ApiError(422, "invalid_annotation_set")
        if data.status == "labeled" and not data.spans:
            raise ApiError(422, "invalid_annotation_set")
        char_count = item["char_count"]
        seen_exact: set[tuple[str, int, int]] = set()
        for span in data.spans:
            if span.label_id not in valid_labels:
                raise ApiError(422, "invalid_annotation_label")
            if span.start < 0 or span.end > char_count or span.end <= span.start:
                raise ApiError(422, "span_out_of_bounds")
            sig = (span.label_id, span.start, span.end)
            if sig in seen_exact:
                raise ApiError(422, "invalid_annotation_set")
            seen_exact.add(sig)
        if data.spans:
            params = ", ".join("?" for _ in data.spans)
            taken = connection.execute(
                f"SELECT 1 FROM text_spans WHERE id IN ({params}) AND (project_id != ? OR text_id != ?) LIMIT 1",
                (*(span.id for span in data.spans), project_id, text_id),
            )
            if taken.fetchone() is not None:
                raise ApiError(409, "annotation_id_in_use")
        connection.execute("DELETE FROM text_spans WHERE project_id = ? AND text_id = ?", (project_id, text_id))
        connection.executemany(
            "INSERT INTO text_spans (id, project_id, text_id, label_id, start_offset, end_offset) VALUES (?, ?, ?, ?, ?, ?)",
            ((span.id, project_id, text_id, span.label_id, span.start, span.end) for span in data.spans),
        )

    connection.execute(
        "UPDATE text_items SET status = ?, split = ?, revision = revision + 1 WHERE project_id = ? AND id = ?",
        (data.status, data.split, project_id, text_id),
    )
    return read_text_detail(connection, project_id, text_id)


def save_text_annotation_set(database_path: Path, project_id: str, text_id: str, data: TextAnnotationSet) -> TextItemDetail:
    with write_transaction(database_path) as connection:
        return apply_text_annotation_set(connection, project_id, text_id, data)


def texts_router(database_path: Path) -> APIRouter:
    router = APIRouter(prefix="/api/v1/projects/{project_id}/texts")
    upload_slots = Semaphore(2)

    async def read_text_upload(request: Request) -> tuple[list[tuple[str, bytes]], TxtMode, str | None]:
        form = await parse_upload(
            request, max_files=MAX_TEXT_FILES, max_fields=4, max_body=MAX_TEXT_BODY_BYTES,
        )
        try:
            files: list[tuple[str, bytes]] = []
            txt_mode_raw = "document"
            csv_column: str | None = None
            for key, item in form.multi_items():
                if key == "files" and isinstance(item, UploadFile):
                    data = await run_in_threadpool(item.file.read, MAX_TEXT_FILE_BYTES + 1)
                    files.append((item.filename or "", data))
                elif key == "txt_mode" and isinstance(item, str):
                    txt_mode_raw = item
                elif key == "csv_column" and isinstance(item, str):
                    csv_column = item or None
                else:
                    raise ApiError(400, "invalid_multipart")
            if not files:
                raise ApiError(400, "invalid_multipart")
            if txt_mode_raw not in TXT_MODES:
                raise ApiError(422, "invalid_request")
            return files, txt_mode_raw, csv_column  # type: ignore[return-value]
        finally:
            await form.close()

    def ensure_text_project(project_id: str) -> None:
        with connect(database_path, read_only=True, named_rows=True) as connection:
            require_text_project(connection, project_id)

    @router.post("/preview")
    async def preview_texts(project_id: str, request: Request) -> dict:
        await run_in_threadpool(ensure_text_project, project_id)
        async with upload_slots:
            files, txt_mode, csv_column = await read_text_upload(request)
            _, outcomes = await run_in_threadpool(
                prepare_text_uploads, database_path, project_id, files, txt_mode=txt_mode, csv_column=csv_column,
            )
            return {
                "total_valid": sum(item.valid for item in outcomes),
                "total_duplicates": sum(item.duplicates for item in outcomes),
                "total_empty": sum(item.skipped_empty for item in outcomes),
                "files": outcomes,
            }

    @router.post("")
    async def upload_texts(project_id: str, request: Request) -> dict:
        await run_in_threadpool(ensure_text_project, project_id)
        async with upload_slots:
            files, txt_mode, csv_column = await read_text_upload(request)
            prepared, outcomes = await run_in_threadpool(
                prepare_text_uploads, database_path, project_id, files, txt_mode=txt_mode, csv_column=csv_column,
            )
            final = await run_in_threadpool(store_prepared_texts, database_path, project_id, prepared, outcomes)
            return {
                "total_imported": sum(item.imported for item in final),
                "total_duplicates": sum(item.duplicates for item in final),
                "total_empty": sum(item.skipped_empty for item in final),
                "files": final,
            }

    @router.get("")
    def list_texts(
        project_id: str,
        status: AssetStatus | None = None,
        split: AssetSplit | None = None,
        label_id: str | None = None,
        page: int = Query(1, ge=1, le=1_000_000),
        page_size: int = Query(24, ge=1, le=100),
    ) -> TextItemPage:
        where, values = text_filter(project_id, status, split, label_id)
        with connect(database_path, read_only=True, named_rows=True) as connection:
            connection.execute("BEGIN")
            require_text_project(connection, project_id)
            total = connection.execute(f"SELECT count(*) FROM text_items WHERE {where}", values).fetchone()[0]
            rows = connection.execute(
                f"SELECT * FROM text_items WHERE {where} ORDER BY rowid DESC LIMIT ? OFFSET ?",
                (*values, page_size, (page - 1) * page_size),
            ).fetchall()
            items = [summarize_row(connection, row) for row in rows]
            return TextItemPage(items=items, page=page, page_size=page_size, total=total)

    @router.get("/{text_id}")
    def get_text(project_id: str, text_id: str) -> TextItemDetail:
        with connect(database_path, read_only=True, named_rows=True) as connection:
            connection.execute("BEGIN")
            require_text_project(connection, project_id)
            return read_text_detail(connection, project_id, text_id)

    @router.get("/{text_id}/navigation")
    def navigation(
        project_id: str,
        text_id: str,
        status: AssetStatus | None = None,
        split: AssetSplit | None = None,
        label_id: str | None = None,
    ) -> TextNavigation:
        where, values = text_filter(project_id, status, split, label_id)
        with connect(database_path, read_only=True, named_rows=True) as connection:
            connection.execute("BEGIN")
            require_text_project(connection, project_id)
            anchor = connection.execute(
                "SELECT rowid AS sequence, * FROM text_items WHERE project_id = ? AND id = ?",
                (project_id, text_id),
            ).fetchone()
            if anchor is None:
                raise ApiError(404, "text_not_found")
            sequence = anchor["sequence"]
            newer = connection.execute(
                f"SELECT * FROM text_items WHERE {where} AND rowid > ? ORDER BY rowid ASC LIMIT 4",
                (*values, sequence),
            ).fetchall()
            older = connection.execute(
                f"SELECT * FROM text_items WHERE {where} AND rowid < ? ORDER BY rowid DESC LIMIT 4",
                (*values, sequence),
            ).fetchall()
            before = connection.execute(
                f"SELECT count(*) FROM text_items WHERE {where} AND rowid > ?",
                (*values, sequence),
            ).fetchone()[0]
            label_match = True
            if label_id is not None:
                label_match = connection.execute(
                    "SELECT 1 FROM text_items WHERE project_id = ? AND id = ? AND ("
                    "EXISTS (SELECT 1 FROM text_classifications tc WHERE tc.project_id = text_items.project_id AND tc.text_id = text_items.id AND tc.label_id = ?)"
                    " OR EXISTS (SELECT 1 FROM text_spans ts WHERE ts.project_id = text_items.project_id AND ts.text_id = text_items.id AND ts.label_id = ?))",
                    (project_id, text_id, label_id, label_id),
                ).fetchone() is not None
            outside = (
                (status is not None and anchor["status"] != status)
                or (split is not None and anchor["split"] != split)
                or not label_match
            )
            total = connection.execute(f"SELECT count(*) FROM text_items WHERE {where}", values).fetchone()[0] + int(outside)
            return TextNavigation(
                items=[summarize_row(connection, row) for row in [*reversed(newer), anchor, *older]],
                position=before + 1,
                total=total,
                outside_filter=outside,
                previous_id=newer[0]["id"] if newer else None,
                next_id=older[0]["id"] if older else None,
            )

    @router.put("/{text_id}/annotation-set")
    async def put_text_annotations(project_id: str, text_id: str, request: Request) -> TextItemDetail:
        data = await parse_text_annotation_payload(request)
        return await run_in_threadpool(save_text_annotation_set, database_path, project_id, text_id, data)

    return router

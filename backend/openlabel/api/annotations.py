from collections.abc import Sequence
from pathlib import Path
import sqlite3
from typing import Annotated, Literal

from fastapi import Request
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, ValidationError, model_validator
from starlette.requests import ClientDisconnect

from openlabel.api.errors import ApiError
from openlabel.storage.database import write_transaction


MAX_ANNOTATIONS = 1000
MAX_ANNOTATION_BODY = 512 * 1024
MAX_REVISION = 2**53 - 1
AssetStatus = Literal["pending", "labeled", "negative"]
AssetSplit = Literal["unassigned", "train", "val", "test"]
Identifier = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")]
Coordinate = Annotated[FiniteFloat, Field(ge=0)]
Extent = Annotated[FiniteFloat, Field(gt=0)]


class Annotation(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    id: Identifier
    label_id: Identifier
    x: Coordinate
    y: Coordinate
    width: Extent
    height: Extent


class AnnotationSet(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    annotations: list[Annotation] = Field(max_length=MAX_ANNOTATIONS)
    status: AssetStatus
    split: AssetSplit
    base_revision: int = Field(ge=0, le=MAX_REVISION)

    @model_validator(mode="after")
    def validate_set(self):
        if len({box.id for box in self.annotations}) != len(self.annotations):
            raise ValueError("Annotation IDs must be unique.")
        if self.status == "labeled" and not self.annotations:
            raise ValueError("A labeled image requires at least one box.")
        if self.status == "negative" and self.annotations:
            raise ValueError("A negative image cannot have boxes.")
        return self


def annotation_request_schema() -> dict:
    schema = AnnotationSet.model_json_schema()
    schema["properties"]["annotations"]["items"] = schema.pop("$defs")["Annotation"]
    return {"requestBody": {"required": True, "content": {"application/json": {"schema": schema}}}}


async def annotation_payload(request: Request) -> AnnotationSet:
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
        return AnnotationSet.model_validate_json(payload)
    except ValidationError as error:
        raise ApiError(422, "invalid_annotation_set") from error


def get_asset_row(connection: sqlite3.Connection, project_id: str, asset_id: str) -> sqlite3.Row:
    row = connection.execute("SELECT * FROM assets WHERE project_id = ? AND id = ?", (project_id, asset_id)).fetchone()
    if row is None:
        raise ApiError(404, "asset_not_found")
    return row


def read_annotations(connection: sqlite3.Connection, project_id: str, asset_id: str) -> list[Annotation]:
    rows = connection.execute(
        "SELECT id, label_id, x, y, width, height FROM annotations WHERE project_id = ? AND asset_id = ? ORDER BY rowid",
        (project_id, asset_id),
    )
    return [Annotation(**dict(row)) for row in rows]


def validate_boxes(connection: sqlite3.Connection, project_id: str, asset: sqlite3.Row, boxes: Sequence[Annotation]) -> None:
    if any(box.x + box.width > asset["width"] or box.y + box.height > asset["height"] for box in boxes):
        raise ApiError(422, "box_out_of_bounds")
    valid_labels = {row[0] for row in connection.execute("SELECT id FROM labels WHERE project_id = ?", (project_id,))}
    if any(box.label_id not in valid_labels for box in boxes):
        raise ApiError(422, "invalid_annotation_label")
    if boxes:
        params = ", ".join("?" for _ in boxes)
        taken = connection.execute(
            f"SELECT 1 FROM annotations WHERE id IN ({params}) AND (project_id != ? OR asset_id != ?) LIMIT 1",
            (*(box.id for box in boxes), project_id, asset["id"]),
        )
        if taken.fetchone() is not None:
            raise ApiError(409, "annotation_id_in_use")


def save_annotation_set(path: Path, project_id: str, asset_id: str, data: AnnotationSet) -> dict:
    with write_transaction(path) as connection:
        asset = get_asset_row(connection, project_id, asset_id)
        if asset["revision"] != data.base_revision:
            raise ApiError(409, "revision_conflict")
        if asset["revision"] >= MAX_REVISION:
            raise ApiError(409, "revision_limit")
        validate_boxes(connection, project_id, asset, data.annotations)
        connection.execute("DELETE FROM annotations WHERE project_id = ? AND asset_id = ?", (project_id, asset_id))
        connection.executemany(
            "INSERT INTO annotations (id, project_id, asset_id, label_id, x, y, width, height) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ((box.id, project_id, asset_id, box.label_id, box.x, box.y, box.width, box.height) for box in data.annotations),
        )
        connection.execute(
            "UPDATE assets SET status = ?, split = ?, revision = revision + 1 WHERE project_id = ? AND id = ?",
            (data.status, data.split, project_id, asset_id),
        )
        saved = dict(get_asset_row(connection, project_id, asset_id))
        saved["annotations"] = data.annotations
    return saved

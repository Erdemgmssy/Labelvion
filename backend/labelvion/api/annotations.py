from collections.abc import Sequence
import json
from pathlib import Path
import sqlite3
from typing import Annotated, Literal

from fastapi import Request
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, ValidationError, model_validator
from starlette.requests import ClientDisconnect

from labelvion.api.errors import ApiError
from labelvion.api.projects import project_row
from labelvion.storage.database import write_transaction


MAX_ANNOTATIONS = 1000
MAX_POLYGON_POINTS = 500
MAX_ANNOTATION_BODY = 1024 * 1024
MAX_REVISION = 2**53 - 1
AssetStatus = Literal["pending", "labeled", "negative"]
AssetSplit = Literal["unassigned", "train", "val", "test"]
Identifier = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")]
Coordinate = Annotated[FiniteFloat, Field(ge=0)]
Extent = Annotated[FiniteFloat, Field(gt=0)]
PolygonPoint = Annotated[list[Coordinate], Field(min_length=2, max_length=2)]


def polygon_area(points: Sequence[Sequence[float]]) -> float:
    if len(points) < 3:
        return 0.0
    total = 0.0
    count = len(points)
    for index in range(count):
        x1, y1 = points[index]
        x2, y2 = points[(index + 1) % count]
        total += x1 * y2 - x2 * y1
    return abs(total) * 0.5


def polygon_bounds(points: Sequence[Sequence[float]]) -> tuple[float, float, float, float]:
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    return min_x, min_y, max_x - min_x, max_y - min_y


class Annotation(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    id: Identifier
    label_id: Identifier
    x: Coordinate
    y: Coordinate
    width: Extent
    height: Extent
    points: list[PolygonPoint] | None = None

    @model_validator(mode="after")
    def validate_polygon(self):
        if self.points is not None:
            if len(self.points) < 3 or len(self.points) > MAX_POLYGON_POINTS:
                raise ValueError("Polygon requires between 3 and 500 vertices.")
            min_x, min_y, width, height = polygon_bounds(self.points)
            if width <= 0 or height <= 0 or polygon_area(self.points) <= 0:
                raise ValueError("Polygon must have positive area.")
            tolerance = 1e-4
            if (
                abs(self.x - min_x) > tolerance
                or abs(self.y - min_y) > tolerance
                or abs(self.width - width) > tolerance
                or abs(self.height - height) > tolerance
            ):
                raise ValueError("Polygon bounding box must match its vertices.")
        return self


class AnnotationSet(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    annotations: list[Annotation] = Field(default_factory=list, max_length=MAX_ANNOTATIONS)
    classification_label_id: Identifier | None = None
    status: AssetStatus
    split: AssetSplit
    base_revision: int = Field(ge=0, le=MAX_REVISION)

    @model_validator(mode="after")
    def validate_set(self):
        if len({box.id for box in self.annotations}) != len(self.annotations):
            raise ValueError("Annotation IDs must be unique.")
        if self.annotations and self.classification_label_id is not None:
            raise ValueError("Cannot mix box/polygon annotations and image classification label.")
        if self.status == "labeled" and not self.annotations and self.classification_label_id is None:
            raise ValueError("A labeled image requires at least one annotation or class.")
        if self.status == "negative" and (self.annotations or self.classification_label_id is not None):
            raise ValueError("A negative image cannot have annotations or a class.")
        return self


def annotation_request_schema() -> dict:
    schema = AnnotationSet.model_json_schema()
    defs = schema.pop("$defs", None)
    if defs and "Annotation" in defs:
        schema["properties"]["annotations"]["items"] = defs["Annotation"]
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
        """SELECT a.id, a.label_id, a.x, a.y, a.width, a.height, p.points_json
           FROM annotations a
           LEFT JOIN annotation_polygons p ON p.annotation_id = a.id
           WHERE a.project_id = ? AND a.asset_id = ?
           ORDER BY a.rowid""",
        (project_id, asset_id),
    )
    items: list[Annotation] = []
    for row in rows:
        data = dict(row)
        raw_points = data.pop("points_json")
        if raw_points is not None:
            data["points"] = json.loads(raw_points)
        items.append(Annotation(**data))
    return items


def validate_boxes(connection: sqlite3.Connection, project_id: str, asset: sqlite3.Row, boxes: Sequence[Annotation]) -> None:
    width, height = asset["width"], asset["height"]
    for box in boxes:
        if box.x + box.width > width or box.y + box.height > height:
            raise ApiError(422, "box_out_of_bounds")
        if box.points is not None and any(px > width or py > height for px, py in box.points):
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


def read_classification(connection: sqlite3.Connection, project_id: str, asset_id: str) -> str | None:
    row = connection.execute(
        "SELECT label_id FROM asset_classifications WHERE project_id = ? AND asset_id = ? ORDER BY rowid LIMIT 1",
        (project_id, asset_id),
    ).fetchone()
    return row["label_id"] if row is not None else None


def apply_annotation_set(
    connection: sqlite3.Connection,
    project_id: str,
    asset_id: str,
    data: AnnotationSet,
) -> dict:
    """Apply an annotation set within an caller-owned write transaction."""
    project = project_row(connection, project_id)
    task_type = project["task_type"]
    asset = get_asset_row(connection, project_id, asset_id)
    if asset["revision"] != data.base_revision:
        raise ApiError(409, "revision_conflict")
    if asset["revision"] >= MAX_REVISION:
        raise ApiError(409, "revision_limit")

    if task_type == "image_classification":
        if data.annotations:
            raise ApiError(422, "invalid_annotation_set")
        if data.status == "labeled" and data.classification_label_id is None:
            raise ApiError(422, "invalid_annotation_set")
        if data.classification_label_id is not None:
            exists = connection.execute(
                "SELECT 1 FROM labels WHERE project_id = ? AND id = ?",
                (project_id, data.classification_label_id),
            ).fetchone()
            if exists is None:
                raise ApiError(422, "invalid_annotation_label")
        connection.execute("DELETE FROM asset_classifications WHERE project_id = ? AND asset_id = ?", (project_id, asset_id))
        if data.classification_label_id is not None:
            connection.execute(
                "INSERT INTO asset_classifications (project_id, asset_id, label_id) VALUES (?, ?, ?)",
                (project_id, asset_id, data.classification_label_id),
            )
    else:
        if data.classification_label_id is not None:
            raise ApiError(422, "invalid_annotation_set")
        validate_boxes(connection, project_id, asset, data.annotations)
        connection.execute("DELETE FROM annotations WHERE project_id = ? AND asset_id = ?", (project_id, asset_id))
        connection.executemany(
            "INSERT INTO annotations (id, project_id, asset_id, label_id, x, y, width, height) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ((box.id, project_id, asset_id, box.label_id, box.x, box.y, box.width, box.height) for box in data.annotations),
        )
        polygons = [
            (box.id, json.dumps(box.points, allow_nan=False))
            for box in data.annotations if box.points is not None
        ]
        if polygons:
            connection.executemany(
                "INSERT INTO annotation_polygons (annotation_id, points_json) VALUES (?, ?)",
                polygons,
            )

    connection.execute(
        "UPDATE assets SET status = ?, split = ?, revision = revision + 1 WHERE project_id = ? AND id = ?",
        (data.status, data.split, project_id, asset_id),
    )
    saved = dict(get_asset_row(connection, project_id, asset_id))
    saved["annotations"] = data.annotations
    saved["classification_label_id"] = data.classification_label_id
    return saved


def save_annotation_set(path: Path, project_id: str, asset_id: str, data: AnnotationSet) -> dict:
    with write_transaction(path) as connection:
        return apply_annotation_set(connection, project_id, asset_id, data)

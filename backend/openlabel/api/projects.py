from pathlib import Path
import sqlite3
from typing import Literal
import unicodedata
from uuid import uuid4

from fastapi import APIRouter, Response
from pydantic import BaseModel, ConfigDict

from openlabel.api.errors import ApiError
from openlabel.storage.database import connect, write_transaction


TaskType = Literal["object_detection", "image_classification"]


class NameInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str


class ProjectCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    task_type: TaskType = "object_detection"


class Project(BaseModel):
    id: str
    name: str
    task_type: str
    created_at: str
    image_count: int = 0
    completed_count: int = 0


class Label(BaseModel):
    id: str
    name: str
    sort_order: int


def project_row(connection: sqlite3.Connection, project_id: str) -> sqlite3.Row:
    row = connection.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    if row is None:
        raise ApiError(404, "project_not_found")
    return row


def label_row(connection: sqlite3.Connection, project_id: str, label_id: str) -> sqlite3.Row:
    row = connection.execute(
        "SELECT * FROM labels WHERE project_id = ? AND id = ?", (project_id, label_id)
    ).fetchone()
    if row is None:
        raise ApiError(404, "label_not_found")
    return row


def valid_name(raw: str) -> str:
    name = unicodedata.normalize("NFC", raw).strip()
    if not name or len(name) > 120 or any(unicodedata.category(char) in {"Cc", "Cs"} for char in raw):
        raise ApiError(422, "invalid_name")
    return name


def check_label_name(connection: sqlite3.Connection, project_id: str, name: str, excluded_id: str = "") -> None:
    rows = connection.execute("SELECT name FROM labels WHERE project_id = ? AND id != ?", (project_id, excluded_id))
    key = name.casefold()
    if any(unicodedata.normalize("NFC", row[0]).casefold() == key for row in rows):
        raise ApiError(409, "duplicate_label")


def projects_router(database_path: Path) -> APIRouter:
    router = APIRouter(prefix="/api/v1/projects")

    @router.get("")
    def list_projects() -> list[Project]:
        with connect(database_path, read_only=True, named_rows=True) as connection:
            rows = connection.execute(
                """SELECT p.*, count(a.id) AS image_count,
                          coalesce(sum(a.status IN ('labeled', 'negative')), 0) AS completed_count
                   FROM projects p LEFT JOIN assets a ON a.project_id = p.id
                   GROUP BY p.id ORDER BY p.created_at DESC, p.id"""
            )
            return [Project(**dict(row)) for row in rows]

    @router.post("", status_code=201)
    def create_project(data: ProjectCreate) -> Project:
        name = valid_name(data.name)
        project_id = uuid4().hex
        with write_transaction(database_path) as connection:
            connection.execute("INSERT INTO projects (id, name, task_type) VALUES (?, ?, ?)", (project_id, name, data.task_type))
            return Project(**dict(project_row(connection, project_id)))

    @router.get("/{project_id}")
    def get_project(project_id: str) -> Project:
        with connect(database_path, read_only=True, named_rows=True) as connection:
            connection.execute("BEGIN")
            project = dict(project_row(connection, project_id))
            counts = connection.execute(
                "SELECT count(*), coalesce(sum(status IN ('labeled', 'negative')), 0) FROM assets WHERE project_id = ?",
                (project_id,),
            ).fetchone()
            return Project(**project, image_count=counts[0], completed_count=counts[1])

    @router.get("/{project_id}/labels")
    def list_labels(project_id: str) -> list[Label]:
        with connect(database_path, read_only=True, named_rows=True) as connection:
            project_row(connection, project_id)
            rows = connection.execute("SELECT * FROM labels WHERE project_id = ? ORDER BY sort_order", (project_id,))
            return [Label(**dict(row)) for row in rows]

    @router.post("/{project_id}/labels", status_code=201)
    def create_label(project_id: str, data: NameInput) -> Label:
        name = valid_name(data.name)
        label_id = uuid4().hex
        with write_transaction(database_path) as connection:
            project_row(connection, project_id)
            check_label_name(connection, project_id, name)
            order = connection.execute(
                "SELECT coalesce(max(sort_order), -1) + 1 FROM labels WHERE project_id = ?", (project_id,)
            ).fetchone()[0]
            connection.execute(
                "INSERT INTO labels (id, project_id, name, sort_order) VALUES (?, ?, ?, ?)",
                (label_id, project_id, name, order),
            )
            return Label(id=label_id, name=name, sort_order=order)

    @router.patch("/{project_id}/labels/{label_id}")
    def rename_label(project_id: str, label_id: str, data: NameInput) -> Label:
        name = valid_name(data.name)
        with write_transaction(database_path) as connection:
            project_row(connection, project_id)
            label = label_row(connection, project_id, label_id)
            check_label_name(connection, project_id, name, label_id)
            connection.execute("UPDATE labels SET name = ? WHERE project_id = ? AND id = ?", (name, project_id, label_id))
            return Label(id=label_id, name=name, sort_order=label["sort_order"])

    @router.delete("/{project_id}/labels/{label_id}", status_code=204)
    def delete_label(project_id: str, label_id: str) -> Response:
        with write_transaction(database_path) as connection:
            project_row(connection, project_id)
            label_row(connection, project_id, label_id)
            if connection.execute(
                "SELECT 1 FROM annotations WHERE project_id = ? AND label_id = ? LIMIT 1", (project_id, label_id)
            ).fetchone() or connection.execute(
                "SELECT 1 FROM asset_classifications WHERE project_id = ? AND label_id = ? LIMIT 1", (project_id, label_id)
            ).fetchone():
                raise ApiError(409, "label_in_use")
            connection.execute("DELETE FROM labels WHERE project_id = ? AND id = ?", (project_id, label_id))
        return Response(status_code=204)

    return router

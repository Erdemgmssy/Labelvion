from pathlib import Path
import sqlite3
from typing import Literal

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from openlabel.storage.database import DATABASE_VERSION, connect


class HealthResponse(BaseModel):
    status: Literal["ok", "unavailable"]
    database: Literal["ok", "unavailable"]


def health_router(database_path: Path) -> APIRouter:
    router = APIRouter(prefix="/api/v1")

    @router.get("/health", response_model=HealthResponse, responses={503: {"model": HealthResponse}})
    def health() -> HealthResponse | JSONResponse:
        try:
            with connect(database_path, read_only=True) as connection:
                version = connection.execute("PRAGMA user_version").fetchone()[0]
                connection.execute("SELECT id FROM projects LIMIT 1").fetchone()
            if version == DATABASE_VERSION:
                return HealthResponse(status="ok", database="ok")
        except sqlite3.Error:
            pass

        unavailable = HealthResponse(status="unavailable", database="unavailable")
        return JSONResponse(status_code=503, content=unavailable.model_dump())

    return router

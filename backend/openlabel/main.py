from contextlib import asynccontextmanager
import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from openlabel.api.health import health_router
from openlabel.storage.database import migrate


def create_app(data_directory: Path | None = None, frontend_directory: Path | None = None) -> FastAPI:
    if data_directory is None:
        default_directory = Path(os.getenv("LOCALAPPDATA") or Path.home()) / "OpenLabel" / "data"
        data_directory = Path(os.getenv("OPENLABEL_DATA_DIR") or default_directory)
    database_path = data_directory.resolve() / "openlabel.sqlite3"

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        migrate(database_path)
        yield

    app = FastAPI(title="OpenLabel", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    app.include_router(health_router(database_path))

    if frontend_directory is None:
        frontend_directory = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    index_path = frontend_directory / "index.html"
    if index_path.is_file():
        app.mount("/assets", StaticFiles(directory=frontend_directory / "assets"), name="assets")

        @app.get("/", include_in_schema=False)
        def index() -> FileResponse:
            return FileResponse(index_path)

    return app

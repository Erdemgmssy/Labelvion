from contextlib import asynccontextmanager
import os
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from openlabel.api.ai import ai_router, create_ai_services
from openlabel.api.dataset import dataset_router
from openlabel.api.dataset_import import dataset_import_router
from openlabel.api.errors import error_response, install_error_handlers
from openlabel.api.health import health_router
from openlabel.api.media import media_router
from openlabel.api.projects import projects_router
from openlabel.api.texts import texts_router
from openlabel.storage.database import migrate
from openlabel.storage.media import inspect_media


def create_app(
    data_directory: Path | None = None,
    frontend_directory: Path | None = None,
    models_directory: Path | None = None,
) -> FastAPI:
    if data_directory is None:
        default_directory = Path(os.getenv("LOCALAPPDATA") or Path.home()) / "OpenLabel" / "data"
        data_directory = Path(os.getenv("OPENLABEL_DATA_DIR") or default_directory)
    data_directory = data_directory.resolve()
    database_path = data_directory / "openlabel.sqlite3"
    ai_services = create_ai_services(data_directory, database_path, models_directory=models_directory)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        migrate(database_path)
        inspect_media(data_directory, database_path)
        ai_services["manager"].recover_pending_swaps()
        try:
            yield
        finally:
            ai_services["jobs"].shutdown()
            ai_services["cache"].unload_all()

    app = FastAPI(title="OpenLabel", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.state.ai_services = ai_services

    @app.middleware("http")
    async def verify_write_origin(request: Request, next_handler):
        if request.url.path.startswith("/api/") and request.method not in {"GET", "HEAD", "OPTIONS"}:
            expected_origin = f"{request.url.scheme}://{request.headers.get('host', '')}"
            if (request.headers.getlist("origin") != [expected_origin]
                    or request.headers.getlist("x-openlabel-client") != ["web"]):
                return error_response(403, "write_forbidden")
        return await next_handler(request)

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    install_error_handlers(app)
    app.include_router(health_router(database_path))
    app.include_router(projects_router(database_path))
    app.include_router(media_router(data_directory, database_path))
    app.include_router(texts_router(database_path))
    app.include_router(dataset_router(data_directory, database_path))
    app.include_router(dataset_import_router(data_directory, database_path))
    app.include_router(ai_router(data_directory, database_path, ai_services))

    if frontend_directory is None:
        frontend_directory = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    index_path = frontend_directory / "index.html"
    if index_path.is_file():
        app.mount("/assets", StaticFiles(directory=frontend_directory / "assets"), name="assets")

        @app.get("/", include_in_schema=False)
        def index() -> FileResponse:
            return FileResponse(index_path)

    return app

from contextlib import asynccontextmanager
import os
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from labelvion.api.ai import ai_router, create_ai_services
from labelvion.api.dataset import dataset_router
from labelvion.api.dataset_import import dataset_import_router
from labelvion.api.errors import error_response, install_error_handlers
from labelvion.api.health import health_router
from labelvion.api.media import media_router
from labelvion.api.projects import projects_router
from labelvion.api.texts import texts_router
from labelvion.storage.database import migrate
from labelvion.storage.media import inspect_media


def default_data_directory() -> Path:
    override = os.getenv("LABELVION_DATA_DIR") or os.getenv("OPENLABEL_DATA_DIR")
    if override:
        return Path(override)
    local = Path(os.getenv("LOCALAPPDATA") or Path.home())
    current = local / "Labelvion" / "data"
    legacy = local / "OpenLabel" / "data"
    if not (current / "openlabel.sqlite3").is_file() and (
        (legacy / "openlabel.sqlite3").is_file() or (legacy.parent / "models").is_dir()
    ):
        return legacy
    return current


def create_app(
    data_directory: Path | None = None,
    frontend_directory: Path | None = None,
    models_directory: Path | None = None,
) -> FastAPI:
    if data_directory is None:
        data_directory = default_data_directory()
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

    app = FastAPI(title="Labelvion", version="1.0.0", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.state.ai_services = ai_services

    @app.middleware("http")
    async def verify_write_origin(request: Request, next_handler):
        if request.url.path.startswith("/api/") and request.method not in {"GET", "HEAD", "OPTIONS"}:
            expected_origin = f"{request.url.scheme}://{request.headers.get('host', '')}"
            clients = request.headers.getlist("x-labelvion-client") + request.headers.getlist("x-openlabel-client")
            if request.headers.getlist("origin") != [expected_origin] or clients != ["web"]:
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
        brand_assets = {
            "/labelvion.svg": ("labelvion.svg", "image/svg+xml"),
            "/labelvion-light.svg": ("labelvion-light.svg", "image/svg+xml"),
            "/labelvion-dark.svg": ("labelvion-dark.svg", "image/svg+xml"),
            "/labelvion.ico": ("labelvion.ico", "image/x-icon"),
            "/favicon-32.png": ("favicon-32.png", "image/png"),
            "/apple-touch-icon.png": ("apple-touch-icon.png", "image/png"),
        }
        for route_path, (filename, media_type) in brand_assets.items():
            asset_path = frontend_directory / filename
            if asset_path.is_file():
                def _serve_asset(p: Path = asset_path, mt: str = media_type) -> FileResponse:
                    return FileResponse(p, media_type=mt)
                app.add_api_route(route_path, _serve_asset, methods=["GET"], include_in_schema=False)

        @app.get("/", include_in_schema=False)
        def index() -> FileResponse:
            return FileResponse(index_path)

    return app

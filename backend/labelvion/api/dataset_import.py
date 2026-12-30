from hashlib import file_digest
import hmac
from pathlib import Path
import re
from secrets import token_bytes
from uuid import uuid4

from anyio import Semaphore
import cv2
from fastapi import APIRouter, Request
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from labelvion.api.errors import ApiError
from labelvion.api.media import parse_upload
from labelvion.api.projects import Project, valid_name
from labelvion.importers.archive import MAX_ARCHIVE_BYTES
from labelvion.importers.detection import ImportFormat, ImportSummary, import_archive, preview_archive


TOKEN = re.compile(r'([a-f0-9]{32})\.([a-f0-9]{64})')


class ImportPreview(ImportSummary):
    token: str


def dataset_import_router(root: Path, database: Path) -> APIRouter:
    router = APIRouter(prefix='/api/v1/dataset-imports')
    slots = Semaphore(1)
    secret = token_bytes(32)

    def inspect(archive: UploadFile, file_format: ImportFormat, name: str, token: str | None) -> ImportPreview | Project:
        if archive.size is None or archive.size > MAX_ARCHIVE_BYTES:
            raise ApiError(413, 'import_limit')
        digest = file_digest(archive.file, 'sha256').hexdigest()
        archive.file.seek(0)

        def sign(project_id: str) -> str:
            message = f'{project_id}:{file_format}:{digest}:{name}'.encode('utf-8')
            return hmac.digest(secret, message, 'sha256').hex()

        try:
            if token is None:
                summary = preview_archive(archive.file, file_format)
                project_id = uuid4().hex
                return ImportPreview(**summary.model_dump(), token=f'{project_id}.{sign(project_id)}')
            match = TOKEN.fullmatch(token)
            if not match or not hmac.compare_digest(match[2], sign(match[1])):
                raise ApiError(409, 'import_preview_changed')
            return import_archive(root, database, archive.file, file_format, match[1], name)
        except (OSError, cv2.error) as error:
            raise ApiError(500, 'import_save_failed') from error

    async def handle(request: Request, file_format: ImportFormat, apply: bool) -> ImportPreview | Project:
        async with slots:
            fields = {'archive', 'name', 'token'} if apply else {'archive', 'name'}
            form = await parse_upload(request, max_files=1, max_fields=len(fields) - 1, max_body=MAX_ARCHIVE_BYTES + 64 * 1024)
            try:
                if set(form) != fields or len(form.multi_items()) != len(fields):
                    raise ApiError(400, 'invalid_multipart')
                archive, name, token = form['archive'], form['name'], form.get('token')
                if not isinstance(archive, UploadFile) or not isinstance(name, str) or (apply and not isinstance(token, str)):
                    raise ApiError(400, 'invalid_multipart')
                return await run_in_threadpool(inspect, archive, file_format, valid_name(name), token)
            finally:
                await form.close()

    @router.post('/{file_format}/preview', response_model=ImportPreview)
    async def preview(request: Request, file_format: ImportFormat):
        return await handle(request, file_format, False)

    @router.post('/{file_format}', response_model=Project, status_code=201)
    async def apply(request: Request, file_format: ImportFormat):
        return await handle(request, file_format, True)

    return router

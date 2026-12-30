from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import logging
from pathlib import Path, PurePosixPath
import sqlite3
from tempfile import TemporaryDirectory
from typing import BinaryIO, Iterator, Literal
from uuid import uuid4
from zipfile import BadZipFile, ZipFile
import zlib

import cv2
from pydantic import BaseModel
import yaml

from openlabel.api.annotations import AssetSplit
from openlabel.api.errors import ApiError
from openlabel.api.projects import Project
from openlabel.imaging.images import checked_dimensions, encode_image, perceptual_hash, prepare_image
from openlabel.importers.archive import MAX_EXPANDED_BYTES, Members, check_directory_size
from openlabel.importers.formats import ImportBox, ImportDataset, invalid, read_coco, read_yolo
from openlabel.storage.database import write_transaction
from openlabel.storage.media import MAX_FILE_BYTES, SUFFIXES, media_directory, media_file


ImportFormat = Literal['yolo', 'coco']
MAX_IMAGES = 2000
MAX_TOTAL_PIXELS = 500_000_000
logger = logging.getLogger('uvicorn.error')


class ImportSummary(BaseModel):
    labels: list[str]
    images: int
    boxes: int
    negative: int
    splits: dict[AssetSplit, int]


@dataclass
class PreparedImage:
    id: str
    name: str
    split: AssetSplit
    media_path: str
    digest: str
    width: int
    height: int
    boxes: list[ImportBox]
    phash: str | None = None


@contextmanager
def validated_archive(source: BinaryIO) -> Iterator[Members]:
    check_directory_size(source)
    try:
        with ZipFile(source) as archive:
            yield Members(archive)
    except (BadZipFile, EOFError, NotImplementedError, UnicodeError, zlib.error) as error:
        raise ApiError(422, 'invalid_import_zip') from error


def validate_box(box: ImportBox, width: int, height: int, file_format: ImportFormat) -> ImportBox:
    x, y, w, h = box.coordinates
    if w <= 0 or h <= 0:
        raise invalid()
    if file_format == 'coco':
        if x < 0 or y < 0 or x + w > width or y + h > height:
            raise ApiError(422, 'box_out_of_bounds')
        return box
    x, y, w, h = x * width, y * height, w * width, h * height
    x2, y2 = x + w, y + h
    # Exported YOLO values are rounded to 15 significant digits.
    epsilon = 1e-12 * max(width, height)
    if x < -epsilon or y < -epsilon or x2 > width + epsilon or y2 > height + epsilon:
        raise ApiError(422, 'box_out_of_bounds')
    x, y = max(x, 0), max(y, 0)
    w, h = min(x2, width) - x, min(y2, height) - y
    if w <= 0 or h <= 0:
        raise invalid()
    return ImportBox(box.label, (x, y, min(w, width - x), min(h, height - y)))


def prepare_archive(source: BinaryIO, file_format: ImportFormat, staging: Path | None = None) -> tuple[ImportDataset, list[PreparedImage]]:
    seen: set[str] = set()
    prepared: list[PreparedImage] = []
    total_pixels = stored_bytes = 0
    with validated_archive(source) as members:
        try:
            dataset = read_yolo(members) if file_format == 'yolo' else read_coco(members)
        except (ValueError, OverflowError, RecursionError, yaml.YAMLError) as error:
            raise invalid() from error
        if not dataset.images:
            raise ApiError(422, 'import_missing_file')
        if len(dataset.images) > MAX_IMAGES:
            raise ApiError(413, 'import_limit')
        for record in dataset.images:
            name = PurePosixPath(record.path).name
            suffix = SUFFIXES[PurePosixPath(name).suffix.lower()]
            data = members.read(record.path, MAX_FILE_BYTES)
            digest = sha256(data).hexdigest()
            if digest in seen:
                raise ApiError(409, 'duplicate_image')
            seen.add(digest)
            width, height = checked_dimensions(data, suffix)
            total_pixels += width * height
            if total_pixels > MAX_TOTAL_PIXELS:
                raise ApiError(413, 'import_limit')
            if record.dimensions is not None and record.dimensions != (width, height):
                raise ApiError(422, 'import_dimensions_changed')
            boxes = [validate_box(box, width, height, file_format) for box in record.boxes]
            # Annotation coordinates use the raster in the archive, before EXIF transforms.
            image, thumbnail = prepare_image(data, suffix, (width, height), orient=False)
            phash = perceptual_hash(image) if staging is not None else None
            asset_id = uuid4().hex
            filename = f'{asset_id}{suffix}'
            if staging is not None:
                for destination, pixels, extension in ((filename, image, suffix), (f'{asset_id}.thumb', thumbnail, '.png')):
                    encoded = encode_image(pixels, extension)
                    stored_bytes += encoded.nbytes
                    if stored_bytes > MAX_EXPANDED_BYTES:
                        raise ApiError(413, 'import_limit')
                    (staging / destination).write_bytes(encoded)
            prepared.append(PreparedImage(asset_id, name, record.split, f'media/{filename}', digest, width, height, boxes, phash))
    return dataset, prepared


def preview_archive(source: BinaryIO, file_format: ImportFormat) -> ImportSummary:
    dataset, images = prepare_archive(source, file_format)
    splits = Counter(image.split for image in images)
    return ImportSummary(labels=dataset.labels, images=len(images), boxes=sum(len(image.boxes) for image in images),
                         negative=sum(not image.boxes for image in images), splits=dict(splits))


def save_project(connection: sqlite3.Connection, project_id: str, name: str, dataset: ImportDataset,
                 images: list[PreparedImage]) -> Project:
    if connection.execute('SELECT 1 FROM projects WHERE id = ?', (project_id,)).fetchone():
        raise ApiError(409, 'import_already_applied')
    connection.execute('INSERT INTO projects (id, name) VALUES (?, ?)', (project_id, name))
    label_ids = {label: uuid4().hex for label in dataset.labels}
    connection.executemany('INSERT INTO labels (id, project_id, name, sort_order) VALUES (?, ?, ?, ?)',
                           ((label_ids[label], project_id, label, index) for index, label in enumerate(dataset.labels)))
    connection.executemany(
        '''INSERT INTO assets (id, project_id, original_name, media_path, content_digest, width, height, status, split, revision, phash)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)''',
        ((image.id, project_id, image.name, image.media_path, image.digest, image.width, image.height,
          'labeled' if image.boxes else 'negative', image.split, image.phash) for image in images),
    )
    connection.executemany(
        'INSERT INTO annotations (id, project_id, asset_id, label_id, x, y, width, height) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
        ((uuid4().hex, project_id, image.id, label_ids[box.label], *box.coordinates) for image in images for box in image.boxes),
    )
    row = connection.execute('SELECT * FROM projects WHERE id = ?', (project_id,)).fetchone()
    return Project(**dict(row), image_count=len(images), completed_count=len(images))


def import_archive(root: Path, database: Path, source: BinaryIO, file_format: ImportFormat, project_id: str, name: str) -> Project:
    moved: list[Path] = []
    with TemporaryDirectory(prefix='dataset-', dir=media_directory(root, 'tmp')) as directory:
        staging = Path(directory)
        try:
            dataset, images = prepare_archive(source, file_format, staging)
            for image in images:
                media = media_file(root, image.id, image.media_path)
                thumbnail = media_file(root, image.id, image.media_path, thumbnail=True)
                for source_path, destination in ((staging / media.name, media), (staging / f'{image.id}.thumb', thumbnail)):
                    source_path.rename(destination)
                    moved.append(destination)
            with write_transaction(database) as connection:
                return save_project(connection, project_id, name, dataset, images)
        except BaseException:
            for path in moved:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    logger.warning('Could not remove incomplete dataset media.')
            raise

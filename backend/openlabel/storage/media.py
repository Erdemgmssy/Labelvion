from hashlib import sha256
import logging
from pathlib import Path
import re
from typing import BinaryIO
from uuid import uuid4

import cv2

from openlabel.api.errors import ApiError
from openlabel.imaging.images import checked_dimensions, encode_image, perceptual_hash, prepare_image
from openlabel.storage.database import connect, write_transaction


MAX_FILE_BYTES = 20 * 1024 * 1024
ASSET_ID = re.compile(r"[a-f0-9]{32}")
SUFFIXES = {".jpg": ".jpg", ".jpeg": ".jpg", ".png": ".png"}
logger = logging.getLogger("uvicorn.error")


def is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def media_directory(root: Path, name: str) -> Path:
    directory = root / name
    if is_link(directory) or not directory.is_dir() or directory.resolve().parent != root:
        raise ApiError(500, "media_unavailable")
    return directory


def media_file(root: Path, asset_id: str, media_path: str, *, thumbnail: bool = False) -> Path:
    if not ASSET_ID.fullmatch(asset_id) or media_path not in {f"media/{asset_id}.jpg", f"media/{asset_id}.png"}:
        raise ApiError(404, "media_missing")
    directory = media_directory(root, "thumbnails" if thumbnail else "media")
    filename = f"{asset_id}.png" if thumbnail else media_path.removeprefix("media/")
    path = directory / filename
    if is_link(path) or path.resolve().parent != directory:
        raise ApiError(404, "media_missing")
    return path


def inspect_media(root: Path, database_path: Path) -> None:
    for name in ("media", "thumbnails", "tmp"):
        (root / name).mkdir(exist_ok=True)
        media_directory(root, name)

    missing_media = missing_thumbnails = 0
    expected: dict[str, set[str]] = {"media": set(), "thumbnails": set()}
    with connect(database_path, read_only=True) as connection:
        for asset_id, relative_path in connection.execute("SELECT id, media_path FROM assets"):
            for name, thumbnail in (("media", False), ("thumbnails", True)):
                try:
                    path = media_file(root, asset_id, relative_path, thumbnail=thumbnail)
                except ApiError:
                    exists = False
                else:
                    expected[name].add(path.name)
                    exists = path.is_file()
                if not exists:
                    if thumbnail:
                        missing_thumbnails += 1
                    else:
                        missing_media += 1

    untracked = sum(
        path.name not in expected[name] for name in expected for path in media_directory(root, name).iterdir()
    )
    temporary = sum(1 for _ in media_directory(root, "tmp").iterdir())
    if missing_media or missing_thumbnails or untracked or temporary:
        logger.warning(
            "Media inventory: %d missing images, %d missing previews, %d untracked entries, %d temporary entries. No entries removed.",
            missing_media, missing_thumbnails, untracked, temporary,
        )


def display_name(raw: str) -> str:
    basename = raw.replace("\\", "/").rsplit("/", 1)[-1]
    return "".join(char for char in basename if char.isprintable())[-255:]


def store_image(root: Path, database_path: Path, project_id: str, name: str, source: BinaryIO) -> str:
    suffix = SUFFIXES.get(Path(name).suffix.lower())
    if suffix is None:
        raise ApiError(422, "unsupported_image")
    data = source.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise ApiError(413, "file_limit")
    dimensions = checked_dimensions(data, suffix)
    digest = sha256(data).hexdigest()
    with connect(database_path, read_only=True) as connection:
        if connection.execute("SELECT 1 FROM assets WHERE project_id = ? AND content_digest = ?", (project_id, digest)).fetchone():
            raise ApiError(409, "duplicate_image")

    asset_id = uuid4().hex
    relative_path = f"media/{asset_id}{suffix}"
    image_path = media_file(root, asset_id, relative_path)
    thumbnail_path = media_file(root, asset_id, relative_path, thumbnail=True)
    staging = media_directory(root, "tmp") / f"import-{asset_id}"
    image, thumbnail = prepare_image(data, suffix, dimensions)
    height, width = image.shape[:2]
    phash = perceptual_hash(image)
    moved: list[Path] = []
    staged_image = staging / "image"
    staged_thumbnail = staging / "thumbnail"
    staging.mkdir()
    try:
        with staged_image.open("xb") as output:
            output.write(encode_image(image, suffix))
        with staged_thumbnail.open("xb") as output:
            output.write(encode_image(thumbnail, ".png"))

        # File preparation and moves are outside the short SQLite write transaction.
        for staged, destination in ((staged_image, image_path), (staged_thumbnail, thumbnail_path)):
            staged.rename(destination)
            moved.append(destination)
        with write_transaction(database_path) as connection:
            inserted = connection.execute(
                """INSERT INTO assets (id, project_id, original_name, media_path, content_digest, width, height, phash)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (project_id, content_digest) DO NOTHING""",
                (asset_id, project_id, name, relative_path, digest, width, height, phash),
            )
            if not inserted.rowcount:
                raise ApiError(409, "duplicate_image")
    except Exception:
        for path in moved:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                logger.warning("Could not remove an incomplete managed media file.")
        raise
    finally:
        try:
            staged_image.unlink(missing_ok=True)
            staged_thumbnail.unlink(missing_ok=True)
            staging.rmdir()
        except OSError:
            logger.warning("Could not remove a managed staging entry.")
    return asset_id

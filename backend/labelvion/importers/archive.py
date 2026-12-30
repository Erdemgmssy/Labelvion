import os
from ntpath import isreserved
from pathlib import PurePosixPath
import stat
from struct import unpack_from
from typing import BinaryIO
import unicodedata
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo

from labelvion.api.errors import ApiError


MAX_ARCHIVE_BYTES = 100 * 1024 * 1024
MAX_EXPANDED_BYTES = 512 * 1024 * 1024
MAX_MEMBERS = 4096
MAX_CENTRAL_BYTES = 4 * 1024 * 1024


def safe_path(raw: str) -> str:
    parts = raw.split('/')
    if (len(raw) > 1024 or len(parts) > 24 or any(
        not part or part in {'.', '..'} or len(part) > 255 or part.endswith(('.', ' '))
        or any(char in '\\:<>"|?*' or not char.isprintable() for char in part)
        or isreserved(part)
        for part in parts
    )):
        raise ApiError(422, 'unsafe_import_path')
    return raw


def check_directory_size(source: BinaryIO) -> None:
    # Bound the central directory before ZipFile can allocate entries for it.
    length = source.seek(0, os.SEEK_END)
    start = max(0, length - 65_557)
    source.seek(start)
    tail = source.read()
    index = tail.rfind(b'PK\x05\x06')
    if index < 0 or len(tail) - index < 22:
        raise ApiError(422, 'invalid_import_zip')
    disk, central_disk, disk_count, count, size, offset, comment = unpack_from('<4H2IH', tail, index + 4)
    if count > MAX_MEMBERS or size > MAX_CENTRAL_BYTES:
        raise ApiError(413, 'import_limit')
    if disk or central_disk or disk_count != count or offset + size != start + index or index + 22 + comment != len(tail):
        raise ApiError(422, 'invalid_import_zip')
    if start + index >= 20:
        source.seek(start + index - 20)
        if source.read(4) == b'PK\x06\x07':
            raise ApiError(422, 'invalid_import_zip')
    source.seek(0)


class Members:
    def __init__(self, archive: ZipFile):
        self.archive = archive
        self.files: dict[str, ZipInfo] = {}
        entries = archive.infolist()
        if len(entries) > MAX_MEMBERS or sum(entry.file_size for entry in entries) > MAX_EXPANDED_BYTES:
            raise ApiError(413, 'import_limit')
        explicit: set[str] = set()
        prefixes: dict[str, tuple[str, bool]] = {}
        for entry in entries:
            directory = entry.is_dir()
            name = safe_path(entry.orig_filename.removesuffix('/') if directory else entry.orig_filename)
            mode = stat.S_IFMT(entry.external_attr >> 16)
            if (entry.flag_bits & 1 or entry.compress_type not in {ZIP_STORED, ZIP_DEFLATED}
                    or mode not in {0, stat.S_IFDIR if directory else stat.S_IFREG}
                    or (directory and entry.file_size)):
                raise ApiError(422, 'invalid_import_zip')
            parents = [str(parent) for parent in PurePosixPath(name).parents if str(parent) != '.']
            for path, is_directory in [(name, directory), *((parent, True) for parent in parents)]:
                key = unicodedata.normalize('NFC', path).casefold()
                if prefixes.setdefault(key, (path, is_directory)) != (path, is_directory):
                    raise ApiError(422, 'unsafe_import_path')
            if name in explicit:
                raise ApiError(422, 'unsafe_import_path')
            explicit.add(name)
            if not directory:
                self.files[name] = entry

    def read(self, name: str, limit: int) -> bytes:
        if name not in self.files:
            raise ApiError(422, 'import_missing_file')
        entry = self.files[name]
        if entry.file_size > limit:
            raise ApiError(413, 'import_limit')
        with self.archive.open(entry) as member:
            data = member.read(limit + 1)
        if len(data) != entry.file_size or len(data) > limit:
            raise ApiError(422, 'invalid_import_zip')
        return data

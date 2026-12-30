import csv
from dataclasses import dataclass, field
from hashlib import sha256
from io import StringIO
from pathlib import Path
from typing import Literal
from uuid import uuid4

from labelvion.api.errors import ApiError
from labelvion.storage.database import connect, write_transaction
from labelvion.storage.media import display_name


MAX_TEXT_FILE_BYTES = 20 * 1024 * 1024
MAX_TEXT_BODY_BYTES = 50 * 1024 * 1024
MAX_TEXT_FILES = 20
MAX_TEXT_CHARS = 500_000
MAX_IMPORT_ITEMS = 5_000
TXT_MODES = ("document", "lines")
TxtMode = Literal["document", "lines"]
COMMON_TEXT_COLUMNS = frozenset({
    "text", "content", "sentence", "review", "comment", "message", "body", "document",
    "metin", "yorum", "icerik", "içerik", "cumle", "cümle",
})


@dataclass(frozen=True)
class PreparedText:
    id: str
    original_name: str
    source_row: int | None
    content: str
    char_count: int
    digest: str


@dataclass
class FileImportOutcome:
    name: str
    valid: int = 0
    imported: int = 0
    duplicates: int = 0
    skipped_empty: int = 0
    columns: list[str] = field(default_factory=list)
    selected_column: str | None = None
    samples: list[str] = field(default_factory=list)
    error: str | None = None


def normalize_line_endings(raw: str) -> str:
    return raw.replace("\r\n", "\n").replace("\r", "\n")


def decode_utf8(data: bytes) -> str:
    if len(data) > MAX_TEXT_FILE_BYTES:
        raise ApiError(413, "file_limit")
    if b"\x00" in data:
        raise ApiError(422, "invalid_utf8")
    try:
        decoded = data.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise ApiError(422, "invalid_utf8") from error
    return normalize_line_endings(decoded)


def _extract_txt(text: str, txt_mode: TxtMode) -> tuple[list[tuple[int | None, str]], int]:
    if txt_mode == "lines":
        records: list[tuple[int | None, str]] = []
        skipped = 0
        for row_num, line in enumerate(text.split("\n"), 1):
            if not line.strip():
                skipped += 1
                continue
            records.append((row_num, line))
        if not records:
            raise ApiError(422, "empty_text_file")
        return records, skipped
    if not text.strip():
        raise ApiError(422, "empty_text_file")
    return [(None, text)], 0


def _extract_csv(text: str, csv_column: str | None) -> tuple[list[tuple[int | None, str]], int, list[str], str | None]:
    try:
        rows = list(csv.reader(StringIO(text, newline="")))
    except csv.Error as error:
        raise ApiError(422, "invalid_csv") from error
    rows = [row for row in rows if any(cell != "" for cell in row)]
    if not rows:
        raise ApiError(422, "empty_text_file")

    first_row = [cell.strip() for cell in rows[0]]
    columns: list[str] = []
    selected_column: str | None = None
    col_index = 0
    data_start = 0

    if csv_column is not None and csv_column.strip():
        wanted = csv_column.strip().casefold()
        columns = first_row
        matched = next((idx for idx, col in enumerate(first_row) if col.casefold() == wanted), None)
        if matched is None:
            raise ApiError(422, "invalid_csv")
        col_index = matched
        selected_column = first_row[matched]
        data_start = 1
    elif len(first_row) > 1:
        columns = first_row
        matched = next((idx for idx, col in enumerate(first_row) if col.casefold() in COMMON_TEXT_COLUMNS), None)
        col_index = matched if matched is not None else 0
        selected_column = first_row[col_index]
        data_start = 1
    else:
        if first_row[0].casefold() in COMMON_TEXT_COLUMNS and len(rows) > 1:
            columns = first_row
            selected_column = first_row[0]
            data_start = 1
        else:
            col_index = 0
            data_start = 0

    records: list[tuple[int | None, str]] = []
    skipped = 0
    for row_number, row in enumerate(rows[data_start:], data_start + 1):
        value = normalize_line_endings(row[col_index]) if col_index < len(row) else ""
        if not value.strip():
            skipped += 1
            continue
        records.append((row_number, value))
    if not records:
        raise ApiError(422, "empty_text_file")
    return records, skipped, columns, selected_column


def prepare_text_uploads(
    database_path: Path,
    project_id: str,
    files: list[tuple[str, bytes]],
    *,
    txt_mode: TxtMode = "document",
    csv_column: str | None = None,
) -> tuple[list[PreparedText], list[FileImportOutcome]]:
    with connect(database_path, read_only=True) as connection:
        existing_digests = {
            row[0] for row in connection.execute("SELECT content_digest FROM text_items WHERE project_id = ?", (project_id,))
        }

    seen = set(existing_digests)
    prepared: list[PreparedText] = []
    outcomes: list[FileImportOutcome] = []

    for raw_name, data in files:
        name = display_name(raw_name) or "untitled.txt"
        outcome = FileImportOutcome(name=name)
        suffix = Path(name).suffix.lower()
        try:
            if suffix not in {".txt", ".csv"}:
                raise ApiError(422, "unsupported_text_file")
            text = decode_utf8(data)
            if suffix == ".txt":
                records, skipped = _extract_txt(text, txt_mode)
            else:
                records, skipped, columns, selected = _extract_csv(text, csv_column)
                outcome.columns = columns
                outcome.selected_column = selected
            outcome.skipped_empty = skipped
            for source_row, content in records:
                if len(content) > MAX_TEXT_CHARS:
                    raise ApiError(413, "text_limit")
                digest = sha256(content.encode("utf-8")).hexdigest()
                if digest in seen:
                    outcome.duplicates += 1
                    continue
                if len(prepared) >= MAX_IMPORT_ITEMS:
                    raise ApiError(413, "text_limit")
                seen.add(digest)
                outcome.valid += 1
                if len(outcome.samples) < 3:
                    outcome.samples.append(content if len(content) <= 120 else content[:120] + "…")
                prepared.append(PreparedText(
                    id=uuid4().hex,
                    original_name=name,
                    source_row=source_row,
                    content=content,
                    char_count=len(content),
                    digest=digest,
                ))
        except ApiError as error:
            outcome.error = error.code
        outcomes.append(outcome)

    return prepared, outcomes


def store_prepared_texts(
    database_path: Path,
    project_id: str,
    prepared: list[PreparedText],
    outcomes: list[FileImportOutcome],
) -> list[FileImportOutcome]:
    if not prepared:
        return outcomes
    inserted_by_file: dict[str, int] = {}
    duplicates_by_file: dict[str, int] = {}
    with write_transaction(database_path) as connection:
        for item in prepared:
            cursor = connection.execute(
                """INSERT INTO text_items (id, project_id, original_name, source_row, content, char_count, content_digest)
                   VALUES (?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT (project_id, content_digest) DO NOTHING""",
                (item.id, project_id, item.original_name, item.source_row, item.content, item.char_count, item.digest),
            )
            if cursor.rowcount:
                inserted_by_file[item.original_name] = inserted_by_file.get(item.original_name, 0) + 1
            else:
                duplicates_by_file[item.original_name] = duplicates_by_file.get(item.original_name, 0) + 1

    # Distribute counts accurately when multiple files share a name by tracking remaining counts.
    for outcome in outcomes:
        if outcome.error:
            continue
        added = min(outcome.valid, inserted_by_file.get(outcome.name, 0))
        outcome.imported = added
        inserted_by_file[outcome.name] = inserted_by_file.get(outcome.name, 0) - added
        extra_dups = min(outcome.valid - added, duplicates_by_file.get(outcome.name, 0))
        outcome.duplicates += extra_dups
        duplicates_by_file[outcome.name] = duplicates_by_file.get(outcome.name, 0) - extra_dups
    return outcomes

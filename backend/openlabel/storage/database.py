from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
import sqlite3
import re


DATABASE_VERSION = 6
MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"


def verify_sqlite_runtime() -> None:
    version = sqlite3.sqlite_version_info
    if version < (3, 51, 3) and version not in {(3, 44, 6), (3, 50, 7)}:
        raise RuntimeError("OpenLabel requires a SQLite runtime with the WAL-reset fix. See README.md.")


@contextmanager
def connect(path: Path, *, read_only: bool = False, named_rows: bool = False) -> Iterator[sqlite3.Connection]:
    uri = f"{path.resolve().as_uri()}?mode={'ro' if read_only else 'rwc'}"
    connection = sqlite3.connect(uri, uri=True, timeout=5, isolation_level=None)
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        if named_rows:
            connection.row_factory = sqlite3.Row
        yield connection
    finally:
        connection.close()


@contextmanager
def write_transaction(path: Path) -> Iterator[sqlite3.Connection]:
    with connect(path, named_rows=True) as connection:
        connection.execute("BEGIN IMMEDIATE")
        with connection:
            yield connection


def migration_files() -> dict[int, Path]:
    files: dict[int, Path] = {}
    for path in sorted(MIGRATIONS.glob("*.sql")):
        match = re.fullmatch(r"(\d{3})_[a-z0-9_]+\.sql", path.name)
        if not match or not 1 <= int(match[1]) <= DATABASE_VERSION:
            raise RuntimeError(f"Invalid migration filename or version: {path.name}.")
        version = int(match[1])
        if version in files:
            raise RuntimeError(f"Multiple migrations for version {version:03d}.")
        files[version] = path
    for version in range(1, DATABASE_VERSION + 1):
        if version not in files:
            raise RuntimeError(f"Missing migration for version {version:03d}.")
    return files


def migration_authorizer(action: int, *_args: object) -> int:
    if action in {sqlite3.SQLITE_TRANSACTION, sqlite3.SQLITE_SAVEPOINT}:
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


def migrate(path: Path) -> None:
    verify_sqlite_runtime()
    path.parent.mkdir(parents=True, exist_ok=True)
    with connect(path) as connection:
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.execute("BEGIN IMMEDIATE")
        with connection:
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version > DATABASE_VERSION:
                raise RuntimeError("The database schema is newer than this version of OpenLabel.")
            files = migration_files()

            for next_version in range(version + 1, DATABASE_VERSION + 1):
                migration = files[next_version]
                connection.set_authorizer(migration_authorizer)
                try:
                    sql = migration.read_text(encoding="utf-8")
                    statement = ""
                    for line in sql.splitlines(keepends=True):
                        statement += line
                        if sqlite3.complete_statement(statement):
                            connection.execute(statement)
                            statement = ""
                    if not sql.strip() or statement.strip():
                        raise ValueError("Expected complete SQL statements ending with a semicolon.")
                except (OSError, UnicodeError, ValueError, sqlite3.Error) as error:
                    raise sqlite3.OperationalError(f"Invalid migration {migration.name}: {error}") from error
                finally:
                    connection.set_authorizer(None)
                violations = connection.execute("PRAGMA foreign_key_check").fetchall()
                if violations:
                    raise sqlite3.IntegrityError(f"Foreign key violations after migration {migration.name}.")
                connection.execute(f"PRAGMA user_version = {next_version}")

        connection.execute("PRAGMA foreign_keys = ON")
        if connection.execute("PRAGMA journal_mode = WAL").fetchone()[0] != "wal":
            raise RuntimeError("Could not enable SQLite WAL mode on the local data directory.")

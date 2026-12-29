from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
import sqlite3


DATABASE_VERSION = 1
MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"


@contextmanager
def connect(path: Path, *, read_only: bool = False) -> Iterator[sqlite3.Connection]:
    uri = f"{path.resolve().as_uri()}?mode={'ro' if read_only else 'rwc'}"
    connection = sqlite3.connect(uri, uri=True, timeout=5, isolation_level=None)
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        yield connection
    finally:
        connection.close()


def migrate(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with connect(path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        with connection:
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version > DATABASE_VERSION:
                raise RuntimeError("The database schema is newer than this version of OpenLabel.")

            for next_version in range(version + 1, DATABASE_VERSION + 1):
                migration = next(MIGRATIONS.glob(f"{next_version:03d}_*.sql"))
                statement = ""
                for line in migration.read_text(encoding="utf-8").splitlines(keepends=True):
                    statement += line
                    if sqlite3.complete_statement(statement):
                        connection.execute(statement)
                        statement = ""
                if statement.strip():
                    raise RuntimeError(f"Incomplete SQL statement in {migration.name}.")
                connection.execute(f"PRAGMA user_version = {next_version}")

        if connection.execute("PRAGMA journal_mode = WAL").fetchone()[0] != "wal":
            raise RuntimeError("Could not enable SQLite WAL mode on the local data directory.")

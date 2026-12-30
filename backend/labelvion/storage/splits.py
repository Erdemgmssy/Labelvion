from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import json
import sqlite3

from labelvion.api.annotations import MAX_REVISION
from labelvion.api.errors import ApiError
from labelvion.api.projects import is_text_task, project_row
from labelvion.storage.database import connect, write_transaction
from labelvion.storage.datasets import SPLITS


RATIO_SCALE = 10_000
ALGORITHM = "openlabel-split-v1"


@dataclass(frozen=True)
class Change:
    id: str
    name: str
    previous: str
    next: str


@dataclass(frozen=True)
class Plan:
    token: str
    counts: dict[str, int]
    changes: list[Change]
    eligible: int
    excluded: int
    reassigned: int


def target_counts(total: int, weights: tuple[int, int, int]) -> list[int]:
    active = [i for i, weight in enumerate(weights) if weight]
    if total < len(active):
        raise ApiError(422, "split_too_small")
    ideal = [total * weight for weight in weights]
    counts = [quota // RATIO_SCALE for quota in ideal]
    order = sorted(active, key=lambda i: (-(ideal[i] % RATIO_SCALE), i))
    for i in order[:total - sum(counts)]:
        counts[i] += 1
    for i in active:
        if counts[i] == 0:
            donor = max((j for j in active if counts[j] > 1), key=lambda j: (counts[j] * RATIO_SCALE - ideal[j], -j))
            counts[donor] -= 1
            counts[i] = 1
    return counts


def candidates(connection: sqlite3.Connection, project_id: str) -> tuple[str, list[sqlite3.Row], int]:
    project = project_row(connection, project_id)
    table = "text_items" if is_text_task(project["task_type"]) else "assets"
    rows = connection.execute(
        f"""SELECT id, original_name, status, split, revision FROM {table}
           WHERE project_id = ? AND status IN ('labeled', 'negative') ORDER BY id""", (project_id,),
    ).fetchall()
    excluded = connection.execute(
        f"SELECT count(*) FROM {table} WHERE project_id = ? AND status = 'pending'", (project_id,),
    ).fetchone()[0]
    return table, rows, excluded


def split_token(project_id: str, rows: list[sqlite3.Row], seed: int, weights: tuple[int, int, int]) -> str:
    encoded = json.dumps([ALGORITHM, project_id, seed, weights, [tuple(row) for row in rows]], ensure_ascii=False)
    return sha256(encoded.encode("utf-8")).hexdigest()


def preview_split(database_path: Path, project_id: str, seed: int, weights: tuple[int, int, int]) -> Plan:
    with connect(database_path, read_only=True, named_rows=True) as connection:
        connection.execute("BEGIN")
        _, rows, excluded = candidates(connection, project_id)
    counts = target_counts(len(rows), weights)
    ordered = sorted(rows, key=lambda row: (
        sha256(f"{ALGORITHM}:{seed}:{row['id']}".encode("utf-8")).digest(), row["id"],
    ))
    destinations = (split for split, count in zip(SPLITS, counts) for _ in range(count))
    changes = [Change(row["id"], row["original_name"], row["split"], split)
               for row, split in zip(ordered, destinations) if split != row["split"]]
    old_splits = Counter(change.previous for change in changes)
    return Plan(split_token(project_id, rows, seed, weights), dict(zip(SPLITS, counts)), changes, len(rows), excluded,
                sum(old_splits[split] for split in SPLITS))


def apply_split(database_path: Path, project_id: str, seed: int, weights: tuple[int, int, int], token: str) -> Plan:
    try:
        plan = preview_split(database_path, project_id, seed, weights)
    except ApiError as error:
        if error.code == "split_too_small":
            raise ApiError(409, "split_preview_changed") from error
        raise
    if plan.token != token:
        raise ApiError(409, "split_preview_changed")
    with write_transaction(database_path) as connection:
        table, rows, _ = candidates(connection, project_id)
        if split_token(project_id, rows, seed, weights) != token:
            raise ApiError(409, "split_preview_changed")
        revisions = {row["id"]: row["revision"] for row in rows}
        if any(revisions[change.id] >= MAX_REVISION for change in plan.changes):
            raise ApiError(409, "revision_limit")
        connection.executemany(
            f"UPDATE {table} SET split = ?, revision = revision + 1 WHERE project_id = ? AND id = ?",
            ((change.next, project_id, change.id) for change in plan.changes),
        )
    return plan

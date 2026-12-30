import json
import math
from pathlib import Path
import sqlite3
from typing import Any
from uuid import uuid4

from labelvion.ai.adapters import PredictionItem
from labelvion.api.annotations import (
    Annotation,
    AnnotationSet,
    apply_annotation_set,
    get_asset_row,
    polygon_area,
    polygon_bounds,
    read_annotations,
    read_classification,
)
from labelvion.api.errors import ApiError
from labelvion.api.projects import project_row
from labelvion.api.texts import (
    TextAnnotationSet,
    TextSpan,
    apply_text_annotation_set,
    get_text_row,
    read_text_detail,
)
from labelvion.storage.database import connect, write_transaction


MAX_SUGGESTION_PAYLOAD_BYTES = 65_536

LABEL_ALIASES: dict[str, tuple[str, ...]] = {
    "positive": ("positive", "olumlu", "pos"),
    "negative": ("negative", "olumsuz", "neg"),
    "neutral": ("neutral", "nötr", "notr", "neu"),
    "per": ("per", "person", "kişi", "kisi"),
    "org": ("org", "organization", "kurum", "şirket", "sirket"),
    "loc": ("loc", "location", "konum", "yer"),
    "date": ("date", "tarih"),
}


def resolve_mapped_label_id(
    suggested_label: str,
    project_labels: list[dict[str, Any]],
    explicit_map: dict[str, str] | None = None,
) -> str | None:
    if explicit_map:
        direct = explicit_map.get(suggested_label) or explicit_map.get(suggested_label.casefold())
        if direct and any(lbl["id"] == direct for lbl in project_labels):
            return direct
    key = suggested_label.strip().casefold()
    by_name = {lbl["name"].strip().casefold(): lbl["id"] for lbl in project_labels}
    if key in by_name:
        return by_name[key]
    for canonical, aliases in LABEL_ALIASES.items():
        if key in aliases:
            for alias in aliases:
                if alias in by_name:
                    return by_name[alias]
    # Also check prefix / comma-separated ImageNet synonyms (e.g., "tabby, tabby cat")
    for part in key.split(","):
        cleaned = part.strip()
        if cleaned in by_name:
            return by_name[cleaned]
    return None


def project_labels_list(connection: sqlite3.Connection, project_id: str) -> list[dict[str, Any]]:
    rows = connection.execute(
        "SELECT id, name, sort_order FROM labels WHERE project_id = ? ORDER BY sort_order, id",
        (project_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def _is_finite_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _validate_suggestion_payload(
    connection: sqlite3.Connection,
    project_id: str,
    task_type: str,
    target_type: str,
    target_id: str,
    payload: Any,
) -> dict[str, Any]:
    """Validate and canonicalize suggestion payload strictly according to task type."""
    if not isinstance(payload, dict):
        raise ApiError(422, "invalid_annotation_set")

    if task_type == "polygon_segmentation":
        if target_type != "asset":
            raise ApiError(422, "invalid_annotation_set")
        if "points" not in payload:
            raise ApiError(422, "invalid_annotation_set")
        asset = get_asset_row(connection, project_id, target_id)
        pts = payload["points"]
        if (
            not isinstance(pts, list)
            or not (3 <= len(pts) <= 500)
            or any(
                not isinstance(pt, (list, tuple))
                or len(pt) != 2
                or not _is_finite_number(pt[0])
                or not _is_finite_number(pt[1])
                or pt[0] < 0
                or pt[1] < 0
                or pt[0] > asset["width"]
                or pt[1] > asset["height"]
                for pt in pts
            )
            or polygon_area(pts) <= 0
        ):
            raise ApiError(422, "invalid_annotation_set")
        min_x, min_y, w, h = polygon_bounds(pts)
        if w <= 0 or h <= 0:
            raise ApiError(422, "invalid_annotation_set")
        sanitized: dict[str, Any] = {
            "x": float(min_x),
            "y": float(min_y),
            "width": float(w),
            "height": float(h),
            "points": [[float(p[0]), float(p[1])] for p in pts],
        }
    elif task_type == "object_detection":
        if target_type != "asset":
            raise ApiError(422, "invalid_annotation_set")
        asset = get_asset_row(connection, project_id, target_id)
        raw_x = payload.get("x")
        raw_y = payload.get("y")
        raw_w = payload.get("width")
        raw_h = payload.get("height")
        if not all(_is_finite_number(v) for v in (raw_x, raw_y, raw_w, raw_h)):
            raise ApiError(422, "invalid_annotation_set")
        x = float(raw_x)
        y = float(raw_y)
        w = float(raw_w)
        h = float(raw_h)
        if x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > asset["width"] or y + h > asset["height"]:
            raise ApiError(422, "box_out_of_bounds")
        sanitized = {"x": x, "y": y, "width": w, "height": h}
    elif task_type == "span_annotation":
        if target_type != "text":
            raise ApiError(422, "invalid_annotation_set")
        item = get_text_row(connection, project_id, target_id)
        start = payload.get("start")
        end = payload.get("end")
        if not isinstance(start, int) or not isinstance(end, int) or isinstance(start, bool) or isinstance(end, bool):
            raise ApiError(422, "invalid_annotation_set")
        if start < 0 or end <= start or end > item["char_count"]:
            raise ApiError(422, "span_out_of_bounds")
        sanitized = {"start": start, "end": end, "text": item["content"][start:end]}
    elif task_type in {"image_classification", "text_classification", "sentiment_analysis"}:
        sanitized = dict(payload)
    else:
        raise ApiError(422, "invalid_annotation_set")

    try:
        encoded = json.dumps(sanitized, allow_nan=False)
    except (TypeError, ValueError) as error:
        raise ApiError(422, "invalid_annotation_set") from error
    if len(encoded) > MAX_SUGGESTION_PAYLOAD_BYTES:
        raise ApiError(413, "annotation_body_limit")
    return sanitized


def _serialize_suggestion(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    data["payload"] = json.loads(data.pop("payload_json"))
    return data


def store_suggestions(
    database_path: Path,
    project_id: str,
    target_type: str,
    target_id: str,
    target_revision: int,
    predictions: list[PredictionItem],
    *,
    class_map: dict[str, str] | None = None,
    replace_pending: bool = True,
) -> list[dict[str, Any]]:
    with write_transaction(database_path) as connection:
        project_row(connection, project_id)
        labels = project_labels_list(connection, project_id)
        if replace_pending:
            connection.execute(
                """DELETE FROM ai_suggestions
                   WHERE project_id = ? AND target_type = ? AND target_id = ? AND status = 'pending'""",
                (project_id, target_type, target_id),
            )
        inserted_ids: list[str] = []
        for item in predictions:
            sug_id = uuid4().hex
            mapped_id = resolve_mapped_label_id(item.label, labels, class_map)
            connection.execute(
                """INSERT INTO ai_suggestions
                   (id, project_id, target_type, target_id, target_revision, task_type, model_id, model_version,
                    suggested_label, mapped_label_id, confidence, payload_json, status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending')""",
                (
                    sug_id,
                    project_id,
                    target_type,
                    target_id,
                    target_revision,
                    item.task_type,
                    item.model_id,
                    item.model_version,
                    item.label,
                    mapped_id,
                    float(item.confidence),
                    json.dumps(item.payload, allow_nan=False),
                ),
            )
            inserted_ids.append(sug_id)
        if not inserted_ids:
            return []
        placeholders = ", ".join("?" for _ in inserted_ids)
        rows = connection.execute(
            f"SELECT * FROM ai_suggestions WHERE id IN ({placeholders}) ORDER BY confidence DESC, rowid",
            inserted_ids,
        ).fetchall()
        return [_serialize_suggestion(row) for row in rows]


def list_suggestions(
    database_path: Path,
    project_id: str,
    *,
    target_type: str | None = None,
    target_id: str | None = None,
    status: str | None = "pending",
    min_confidence: float | None = None,
) -> list[dict[str, Any]]:
    clauses = ["project_id = ?"]
    params: list[Any] = [project_id]
    if target_type is not None:
        clauses.append("target_type = ?")
        params.append(target_type)
    if target_id is not None:
        clauses.append("target_id = ?")
        params.append(target_id)
    if status is not None and status != "all":
        clauses.append("status = ?")
        params.append(status)
    if min_confidence is not None:
        clauses.append("confidence >= ?")
        params.append(float(min_confidence))
    with connect(database_path, read_only=True, named_rows=True) as connection:
        project_row(connection, project_id)
        rows = connection.execute(
            f"SELECT * FROM ai_suggestions WHERE {' AND '.join(clauses)} ORDER BY confidence DESC, rowid",
            params,
        ).fetchall()
        return [_serialize_suggestion(row) for row in rows]


def update_suggestion(
    database_path: Path,
    project_id: str,
    suggestion_id: str,
    *,
    mapped_label_id: str | None = None,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    with write_transaction(database_path) as connection:
        row = connection.execute(
            "SELECT * FROM ai_suggestions WHERE project_id = ? AND id = ?",
            (project_id, suggestion_id),
        ).fetchone()
        if row is None:
            raise ApiError(404, "suggestion_not_found")
        if row["status"] != "pending":
            raise ApiError(409, "suggestion_already_resolved")
        new_label_id = row["mapped_label_id"]
        if mapped_label_id is not None:
            exists = connection.execute(
                "SELECT 1 FROM labels WHERE project_id = ? AND id = ?",
                (project_id, mapped_label_id),
            ).fetchone()
            if exists is None:
                raise ApiError(422, "invalid_annotation_label")
            new_label_id = mapped_label_id
        new_payload_json = row["payload_json"]
        if payload is not None:
            sanitized = _validate_suggestion_payload(
                connection,
                project_id,
                row["task_type"],
                row["target_type"],
                row["target_id"],
                payload,
            )
            new_payload_json = json.dumps(sanitized, allow_nan=False)
        cursor = connection.execute(
            "UPDATE ai_suggestions SET mapped_label_id = ?, payload_json = ? WHERE id = ? AND status = 'pending'",
            (new_label_id, new_payload_json, suggestion_id),
        )
        if cursor.rowcount != 1:
            raise ApiError(409, "suggestion_already_resolved")
        updated = connection.execute("SELECT * FROM ai_suggestions WHERE id = ?", (suggestion_id,)).fetchone()
        return _serialize_suggestion(updated)


def reject_suggestions(database_path: Path, project_id: str, suggestion_ids: list[str]) -> dict[str, Any]:
    if not suggestion_ids:
        return {"rejected": 0}
    with write_transaction(database_path) as connection:
        project_row(connection, project_id)
        placeholders = ", ".join("?" for _ in suggestion_ids)
        cur = connection.execute(
            f"UPDATE ai_suggestions SET status = 'rejected' WHERE project_id = ? AND status = 'pending' AND id IN ({placeholders})",
            (project_id, *suggestion_ids),
        )
        return {"rejected": cur.rowcount}


def approve_suggestions(
    database_path: Path,
    project_id: str,
    suggestion_ids: list[str],
    *,
    label_override_id: str | None = None,
) -> dict[str, Any]:
    """Atomically apply selected pending suggestions inside a single SQLite write transaction.

    Strictly validates pending status, target revision, label mapping, and task-specific payload
    schema. Any concurrent reject/update, revision conflict, invalid payload, or failure before
    commit rolls back both annotation writes and suggestion status updates together.
    """
    unique_ids = list(dict.fromkeys(suggestion_ids))
    if not unique_ids:
        raise ApiError(422, "invalid_request")

    with write_transaction(database_path) as connection:
        project = project_row(connection, project_id)
        task_type = project["task_type"]
        placeholders = ", ".join("?" for _ in unique_ids)
        rows = connection.execute(
            f"SELECT * FROM ai_suggestions WHERE project_id = ? AND id IN ({placeholders})",
            (project_id, *unique_ids),
        ).fetchall()
        if not rows or len(rows) != len(unique_ids):
            raise ApiError(404, "suggestion_not_found")
        pending = [dict(r) for r in rows if r["status"] == "pending"]
        if not pending or len(pending) != len(rows):
            raise ApiError(409, "suggestion_already_resolved")
        target_keys = {(r["target_type"], r["target_id"]) for r in pending}
        if len(target_keys) != 1:
            raise ApiError(422, "multiple_targets_not_supported")
        target_type, target_id = next(iter(target_keys))
        valid_labels = {row[0] for row in connection.execute("SELECT id FROM labels WHERE project_id = ?", (project_id,))}

        validated_payloads: dict[str, dict[str, Any]] = {}
        for item in pending:
            chosen_label = label_override_id or item["mapped_label_id"]
            if not chosen_label or chosen_label not in valid_labels:
                raise ApiError(422, "suggestion_label_unmapped")
            try:
                raw_payload = json.loads(item["payload_json"])
            except (TypeError, ValueError) as error:
                raise ApiError(422, "invalid_annotation_set") from error
            validated_payloads[item["id"]] = _validate_suggestion_payload(
                connection,
                project_id,
                item["task_type"],
                item["target_type"],
                item["target_id"],
                raw_payload,
            )

        if target_type == "asset":
            asset = get_asset_row(connection, project_id, target_id)
            current_rev = asset["revision"]
            if any(item["target_revision"] != current_rev for item in pending):
                raise ApiError(409, "suggestion_stale")
            existing_boxes = read_annotations(connection, project_id, target_id)
            existing_cls = read_classification(connection, project_id, target_id)
            split = asset["split"]

            if task_type == "image_classification":
                if len(pending) != 1:
                    raise ApiError(422, "multiple_classification_suggestions")
                chosen = label_override_id or pending[0]["mapped_label_id"]
                saved = apply_annotation_set(
                    connection,
                    project_id,
                    target_id,
                    AnnotationSet(
                        annotations=[],
                        classification_label_id=chosen,
                        status="labeled",
                        split=split,
                        base_revision=current_rev,
                    ),
                )
            else:
                new_boxes = list(existing_boxes)
                for item in pending:
                    payload = validated_payloads[item["id"]]
                    chosen = label_override_id or item["mapped_label_id"]
                    if item["task_type"] == "polygon_segmentation":
                        ann = Annotation(
                            id=uuid4().hex,
                            label_id=chosen,
                            x=payload["x"],
                            y=payload["y"],
                            width=payload["width"],
                            height=payload["height"],
                            points=payload["points"],
                        )
                    elif item["task_type"] == "object_detection":
                        ann = Annotation(
                            id=uuid4().hex,
                            label_id=chosen,
                            x=payload["x"],
                            y=payload["y"],
                            width=payload["width"],
                            height=payload["height"],
                        )
                    else:
                        raise ApiError(422, "invalid_annotation_set")
                    new_boxes.append(ann)
                saved = apply_annotation_set(
                    connection,
                    project_id,
                    target_id,
                    AnnotationSet(
                        annotations=new_boxes,
                        classification_label_id=None,
                        status="labeled",
                        split=split,
                        base_revision=current_rev,
                    ),
                )
            new_revision = saved["revision"]
        else:
            detail = read_text_detail(connection, project_id, target_id)
            current_rev = detail.revision
            if any(item["target_revision"] != current_rev for item in pending):
                raise ApiError(409, "suggestion_stale")

            if task_type == "text_classification":
                if len(pending) != 1:
                    raise ApiError(422, "multiple_classification_suggestions")
                chosen = label_override_id or pending[0]["mapped_label_id"]
                saved_detail = apply_text_annotation_set(
                    connection,
                    project_id,
                    target_id,
                    TextAnnotationSet(
                        classification_label_id=chosen,
                        spans=[],
                        status="labeled",
                        split=detail.split,
                        base_revision=current_rev,
                    ),
                )
            else:
                existing_sigs = {(s.label_id, s.start, s.end) for s in detail.spans}
                new_spans = list(detail.spans)
                for item in pending:
                    payload = validated_payloads[item["id"]]
                    chosen = label_override_id or item["mapped_label_id"]
                    sig = (chosen, payload["start"], payload["end"])
                    if sig in existing_sigs:
                        continue
                    existing_sigs.add(sig)
                    new_spans.append(
                        TextSpan(
                            id=uuid4().hex,
                            label_id=chosen,
                            start=payload["start"],
                            end=payload["end"],
                        )
                    )
                saved_detail = apply_text_annotation_set(
                    connection,
                    project_id,
                    target_id,
                    TextAnnotationSet(
                        classification_label_id=None,
                        spans=new_spans,
                        status="labeled",
                        split=detail.split,
                        base_revision=current_rev,
                    ),
                )
            saved = saved_detail.model_dump()
            new_revision = saved_detail.revision

        approved_ids = [item["id"] for item in pending]
        approved_placeholders = ", ".join("?" for _ in approved_ids)
        cursor = connection.execute(
            f"UPDATE ai_suggestions SET status = 'approved' WHERE project_id = ? AND status = 'pending' AND id IN ({approved_placeholders})",
            (project_id, *approved_ids),
        )
        if cursor.rowcount != len(approved_ids):
            raise ApiError(409, "suggestion_already_resolved")
        # Keep remaining pending suggestions on the same target aligned with the new revision after this app-applied change
        connection.execute(
            """UPDATE ai_suggestions SET target_revision = ?
               WHERE project_id = ? AND target_type = ? AND target_id = ? AND status = 'pending' AND target_revision = ?""",
            (new_revision, project_id, target_type, target_id, current_rev),
        )
        return {"approved": len(approved_ids), "target_type": target_type, "target_id": target_id, "revision": new_revision, "saved": saved}

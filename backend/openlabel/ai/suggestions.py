import json
from pathlib import Path
import sqlite3
from typing import Any
from uuid import uuid4

from openlabel.ai.adapters import PredictionItem
from openlabel.api.annotations import (
    Annotation,
    AnnotationSet,
    get_asset_row,
    polygon_area,
    polygon_bounds,
    read_annotations,
    read_classification,
    save_annotation_set,
)
from openlabel.api.errors import ApiError
from openlabel.api.projects import project_row
from openlabel.api.texts import (
    TextAnnotationSet,
    TextSpan,
    get_text_row,
    read_text_detail,
    save_text_annotation_set,
)
from openlabel.storage.database import connect, write_transaction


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
            if not isinstance(payload, dict):
                raise ApiError(422, "invalid_annotation_set")
            sanitized = dict(payload)
            if row["task_type"] == "polygon_segmentation" and "points" in sanitized:
                asset = get_asset_row(connection, project_id, row["target_id"])
                pts = sanitized["points"]
                if (
                    not isinstance(pts, list)
                    or not (3 <= len(pts) <= 500)
                    or any(
                        not isinstance(pt, (list, tuple))
                        or len(pt) != 2
                        or not all(isinstance(v, (int, float)) and v == v and abs(v) != float("inf") for v in pt)
                        or pt[0] < 0 or pt[1] < 0 or pt[0] > asset["width"] or pt[1] > asset["height"]
                        for pt in pts
                    )
                    or polygon_area(pts) <= 0
                ):
                    raise ApiError(422, "invalid_annotation_set")
                min_x, min_y, w, h = polygon_bounds(pts)
                sanitized = {"x": min_x, "y": min_y, "width": w, "height": h, "points": [[float(p[0]), float(p[1])] for p in pts]}
            elif row["task_type"] == "object_detection":
                asset = get_asset_row(connection, project_id, row["target_id"])
                try:
                    x = float(sanitized["x"])
                    y = float(sanitized["y"])
                    w = float(sanitized["width"])
                    h = float(sanitized["height"])
                except (KeyError, TypeError, ValueError) as error:
                    raise ApiError(422, "invalid_annotation_set") from error
                if (
                    any(v != v or abs(v) == float("inf") for v in (x, y, w, h))
                    or x < 0 or y < 0 or w <= 0 or h <= 0
                    or x + w > asset["width"] or y + h > asset["height"]
                ):
                    raise ApiError(422, "box_out_of_bounds")
                sanitized = {"x": x, "y": y, "width": w, "height": h}
            elif row["task_type"] == "span_annotation":
                item = get_text_row(connection, project_id, row["target_id"])
                start = sanitized.get("start")
                end = sanitized.get("end")
                if not isinstance(start, int) or not isinstance(end, int) or isinstance(start, bool) or isinstance(end, bool):
                    raise ApiError(422, "invalid_annotation_set")
                if start < 0 or end <= start or end > item["char_count"]:
                    raise ApiError(422, "span_out_of_bounds")
                sanitized = {"start": start, "end": end, "text": item["content"][start:end]}
            encoded = json.dumps(sanitized, allow_nan=False)
            if len(encoded) > 65_536:
                raise ApiError(413, "annotation_body_limit")
            new_payload_json = encoded
        connection.execute(
            "UPDATE ai_suggestions SET mapped_label_id = ?, payload_json = ? WHERE id = ?",
            (new_label_id, new_payload_json, suggestion_id),
        )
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
    """Apply selected pending suggestions into real annotation tables with strict revision checks.

    Never overwrites existing manual boxes, polygons, or spans; appends approved items atomically.
    Refuses stale suggestions whose target_revision no longer matches the current asset/text revision.
    """
    if not suggestion_ids:
        raise ApiError(422, "invalid_request")

    with connect(database_path, read_only=True, named_rows=True) as connection:
        project = project_row(connection, project_id)
        task_type = project["task_type"]
        placeholders = ", ".join("?" for _ in suggestion_ids)
        rows = connection.execute(
            f"SELECT * FROM ai_suggestions WHERE project_id = ? AND id IN ({placeholders})",
            (project_id, *suggestion_ids),
        ).fetchall()
        if not rows:
            raise ApiError(404, "suggestion_not_found")
        pending = [dict(r) for r in rows if r["status"] == "pending"]
        if not pending:
            raise ApiError(409, "suggestion_already_resolved")
        target_keys = {(r["target_type"], r["target_id"]) for r in pending}
        if len(target_keys) != 1:
            raise ApiError(422, "multiple_targets_not_supported")
        target_type, target_id = next(iter(target_keys))
        valid_labels = {row[0] for row in connection.execute("SELECT id FROM labels WHERE project_id = ?", (project_id,))}

    for item in pending:
        chosen_label = label_override_id or item["mapped_label_id"]
        if not chosen_label or chosen_label not in valid_labels:
            raise ApiError(422, "suggestion_label_unmapped")

    if target_type == "asset":
        with connect(database_path, read_only=True, named_rows=True) as connection:
            asset = get_asset_row(connection, project_id, target_id)
            current_rev = asset["revision"]
            if any(item["target_revision"] != current_rev for item in pending):
                raise ApiError(409, "suggestion_stale")
            existing_boxes = read_annotations(connection, project_id, target_id)
            existing_cls = read_classification(connection, project_id, target_id)
            split = asset["split"]

        if task_type == "image_classification":
            chosen = label_override_id or pending[0]["mapped_label_id"]
            if existing_cls is not None and len(pending) > 1:
                raise ApiError(422, "invalid_annotation_set")
            saved = save_annotation_set(
                database_path,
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
                payload = json.loads(item["payload_json"])
                chosen = label_override_id or item["mapped_label_id"]
                points = payload.get("points")
                if points is not None:
                    min_x, min_y, w, h = polygon_bounds(points)
                    ann = Annotation(
                        id=uuid4().hex,
                        label_id=chosen,
                        x=min_x,
                        y=min_y,
                        width=w,
                        height=h,
                        points=points,
                    )
                else:
                    ann = Annotation(
                        id=uuid4().hex,
                        label_id=chosen,
                        x=float(payload["x"]),
                        y=float(payload["y"]),
                        width=float(payload["width"]),
                        height=float(payload["height"]),
                    )
                new_boxes.append(ann)
            saved = save_annotation_set(
                database_path,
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
        with connect(database_path, read_only=True, named_rows=True) as connection:
            detail = read_text_detail(connection, project_id, target_id)
            current_rev = detail.revision
            if any(item["target_revision"] != current_rev for item in pending):
                raise ApiError(409, "suggestion_stale")

        if task_type == "text_classification":
            chosen = label_override_id or pending[0]["mapped_label_id"]
            saved_detail = save_text_annotation_set(
                database_path,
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
                payload = json.loads(item["payload_json"])
                chosen = label_override_id or item["mapped_label_id"]
                sig = (chosen, int(payload["start"]), int(payload["end"]))
                if sig in existing_sigs:
                    continue
                existing_sigs.add(sig)
                new_spans.append(
                    TextSpan(
                        id=uuid4().hex,
                        label_id=chosen,
                        start=int(payload["start"]),
                        end=int(payload["end"]),
                    )
                )
            saved_detail = save_text_annotation_set(
                database_path,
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
    with write_transaction(database_path) as connection:
        placeholders = ", ".join("?" for _ in approved_ids)
        connection.execute(
            f"UPDATE ai_suggestions SET status = 'approved' WHERE project_id = ? AND id IN ({placeholders})",
            (project_id, *approved_ids),
        )
        # Keep remaining pending suggestions on the same target aligned with the new revision after this app-applied change
        connection.execute(
            """UPDATE ai_suggestions SET target_revision = ?
               WHERE project_id = ? AND target_type = ? AND target_id = ? AND status = 'pending' AND target_revision = ?""",
            (new_revision, project_id, target_type, target_id, current_rev),
        )
    return {"approved": len(approved_ids), "target_type": target_type, "target_id": target_id, "revision": new_revision, "saved": saved}

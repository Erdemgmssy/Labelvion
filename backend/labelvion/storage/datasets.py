from collections import Counter
from dataclasses import dataclass, field
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path
import re
from typing import Literal

from labelvion.api.annotations import polygon_area
from labelvion.api.errors import ApiError
from labelvion.api.projects import is_text_task, project_row
from labelvion.imaging.images import hamming_distance, perceptual_hash_file
from labelvion.storage.database import connect
from labelvion.storage.media import is_link, media_file


SPLITS = ("train", "val", "test")
COMPLETED = ("labeled", "negative")
PHASH_PATTERN = re.compile(r"^[a-f0-9]{16}$")
SIMILAR_HAMMING_THRESHOLD = 6
TEXT_SIMILARITY_THRESHOLD = 0.85
MAX_SIMILAR_PAIRS = 500
TINY_BOX_EDGE = 3.0
OVERLAP_DIFFERENT_CLASS_IOU = 0.85
NEAR_DUPLICATE_SAME_CLASS_IOU = 0.90
IMBALANCE_MIN_RATIO = 5.0
IMBALANCE_MIN_GAP = 4
WHITESPACE_RUN = re.compile(r"\s+")


@dataclass(frozen=True)
class Label:
    id: str
    name: str


@dataclass(frozen=True)
class Box:
    id: str
    project_id: str
    label_id: str
    x: float
    y: float
    width: float
    height: float
    points: tuple[tuple[float, float], ...] | None = None
    invalid_polygon: bool = False


@dataclass(frozen=True)
class Span:
    id: str
    project_id: str
    label_id: str
    start: int
    end: int


@dataclass(frozen=True)
class Image:
    id: str
    original_name: str
    media_path: str
    width: int
    height: int
    status: str
    split: str
    revision: int
    phash: str | None = None
    boxes: list[Box] = field(default_factory=list)
    classification_label_id: str | None = None


@dataclass(frozen=True)
class TextRecord:
    id: str
    original_name: str
    source_row: int | None
    content: str
    char_count: int
    status: str
    split: str
    revision: int
    classification_label_id: str | None = None
    spans: list[Span] = field(default_factory=list)


@dataclass(frozen=True)
class Dataset:
    project_id: str
    labels: list[Label]
    images: dict[str, Image]
    orphan_boxes: int
    task_type: str = "object_detection"
    project_name: str = ""
    template: str | None = None
    texts: dict[str, TextRecord] = field(default_factory=dict)
    orphan_spans: int = 0


@dataclass(frozen=True)
class Finding:
    code: str
    severity: Literal["error", "warning", "info"]
    blocks_export: bool
    asset_id: str | None = None
    name: str | None = None
    count: int = 1
    related_asset_id: str | None = None
    related_name: str | None = None
    label_id: str | None = None
    label_name: str | None = None
    detail: str | None = None


@dataclass(frozen=True)
class SimilarPair:
    asset_id: str
    name: str
    split: str
    related_asset_id: str
    related_name: str
    related_split: str
    distance: int
    similarity: float
    cross_split: bool


@dataclass(frozen=True)
class ExcludedImage:
    id: str
    name: str
    reasons: list[str]


@dataclass
class Review:
    dataset: Dataset
    included: list[Image]
    paths: dict[str, Path]
    excluded: list[ExcludedImage]
    findings: list[Finding]
    splits: dict[str, int]
    similar_pairs: list[SimilarPair] = field(default_factory=list)
    included_texts: list[TextRecord] = field(default_factory=list)

    @property
    def ready(self) -> bool:
        return not any(issue.blocks_export for issue in self.findings)

    def summary(self) -> dict[str, int]:
        return {
            "similar_pairs": len(self.similar_pairs),
            "cross_split_leaks": sum(pair.cross_split for pair in self.similar_pairs),
            "imbalanced_classes": sum(issue.code in {"class_imbalance", "unused_class", "class_absent_in_train"} for issue in self.findings),
            "inconsistent_annotations": sum(
                issue.code in {
                    "tiny_box", "overlapping_different_classes", "near_duplicate_boxes",
                    "inconsistent_similar_labels", "whitespace_span", "overlapping_different_spans",
                }
                for issue in self.findings
            ),
        }

    def token(self) -> str:
        digest = sha256()
        for item in (
            self.dataset.project_id,
            self.dataset.task_type,
            *self.dataset.labels,
            *self.dataset.images.values(),
            *self.dataset.texts.values(),
            *self.findings,
        ):
            digest.update(repr(item).encode("utf-8"))
            digest.update(b"\0")
        return digest.hexdigest()


def load_dataset(database_path: Path, project_id: str) -> Dataset:
    with connect(database_path, read_only=True, named_rows=True) as connection:
        connection.execute("BEGIN")
        project = project_row(connection, project_id)
        task_type = project["task_type"]
        project_name = project["name"]
        template = project["template"] if "template" in project.keys() else None
        labels = [Label(**dict(row)) for row in connection.execute(
            "SELECT id, name FROM labels WHERE project_id = ? ORDER BY sort_order, id", (project_id,)
        )]
        if is_text_task(task_type):
            classifications: dict[str, str] = {}
            if task_type == "text_classification":
                for row in connection.execute(
                    "SELECT text_id, label_id FROM text_classifications WHERE project_id = ? ORDER BY rowid",
                    (project_id,),
                ):
                    classifications.setdefault(row["text_id"], row["label_id"])
            texts = {
                row["id"]: TextRecord(**dict(row), classification_label_id=classifications.get(row["id"]))
                for row in connection.execute(
                    """SELECT id, original_name, source_row, content, char_count, status, split, revision
                       FROM text_items WHERE project_id = ? ORDER BY id""",
                    (project_id,),
                )
            }
            orphan_spans = 0
            if task_type == "span_annotation":
                span_rows = connection.execute(
                    """SELECT s.id, s.project_id, s.text_id, s.label_id, s.start_offset AS start, s.end_offset AS end
                       FROM text_spans s
                       LEFT JOIN text_items t ON t.id = s.text_id
                       WHERE t.project_id = ? OR (s.project_id = ? AND t.id IS NULL)
                       ORDER BY s.start_offset, s.end_offset, s.id""",
                    (project_id, project_id),
                )
                for row in span_rows:
                    fields = dict(row)
                    text_record = texts.get(fields.pop("text_id"))
                    if text_record is None:
                        orphan_spans += 1
                    else:
                        text_record.spans.append(Span(**fields))
            return Dataset(
                project_id, labels, {}, 0, task_type=task_type, project_name=project_name,
                template=template, texts=texts, orphan_spans=orphan_spans,
            )

        classifications = {}
        if task_type == "image_classification":
            for row in connection.execute(
                "SELECT asset_id, label_id FROM asset_classifications WHERE project_id = ? ORDER BY rowid",
                (project_id,),
            ):
                classifications.setdefault(row["asset_id"], row["label_id"])
        images = {row["id"]: Image(**dict(row), classification_label_id=classifications.get(row["id"])) for row in connection.execute(
            """SELECT id, original_name, media_path, width, height, status, split, revision, phash
               FROM assets WHERE project_id = ? ORDER BY id""", (project_id,)
        )}
        rows = connection.execute(
            """SELECT b.id, b.project_id, b.asset_id, b.label_id, b.x, b.y, b.width, b.height, p.points_json
               FROM annotations b
               LEFT JOIN assets a ON a.id = b.asset_id
               LEFT JOIN annotation_polygons p ON p.annotation_id = b.id
               WHERE a.project_id = ? OR (b.project_id = ? AND a.id IS NULL) ORDER BY b.id""",
            (project_id, project_id),
        )
        orphan_boxes = 0
        for row in rows:
            fields = dict(row)
            raw_points = fields.pop("points_json")
            points: tuple[tuple[float, float], ...] | None = None
            invalid_polygon = False
            if raw_points is not None:
                try:
                    parsed = json.loads(raw_points)
                    if not isinstance(parsed, list) or len(parsed) < 3:
                        invalid_polygon = True
                    else:
                        points = tuple((float(pt[0]), float(pt[1])) for pt in parsed if isinstance(pt, list) and len(pt) == 2)
                        if len(points) != len(parsed):
                            invalid_polygon = True
                except (ValueError, TypeError):
                    invalid_polygon = True
            fields["points"] = points
            fields["invalid_polygon"] = invalid_polygon
            image = images.get(fields.pop("asset_id"))
            if image is None:
                orphan_boxes += 1
            else:
                image.boxes.append(Box(**fields))
    return Dataset(
        project_id, labels, images, orphan_boxes, task_type=task_type,
        project_name=project_name, template=template,
    )


def image_label_ids(dataset: Dataset, image: Image) -> list[str]:
    if dataset.task_type == "image_classification":
        return [image.classification_label_id] if image.classification_label_id is not None else []
    return [box.label_id for box in image.boxes if box.project_id == dataset.project_id]


def text_label_ids(dataset: Dataset, item: TextRecord) -> list[str]:
    if dataset.task_type == "text_classification":
        return [item.classification_label_id] if item.classification_label_id is not None else []
    return [span.label_id for span in item.spans if span.project_id == dataset.project_id]


def statistics(dataset: Dataset) -> dict:
    if is_text_task(dataset.task_type):
        records = list(dataset.texts.values())
        states = Counter(item.status for item in records)
        splits = Counter(item.split for item in records)
        objects: Counter[str] = Counter()
        item_counts: Counter[str] = Counter()
        for item in records:
            identifiers = text_label_ids(dataset, item)
            objects.update(identifiers)
            item_counts.update(set(identifiers))
        total = len(records)
        complete = states["labeled"] + states["negative"]
        return {
            "task_type": dataset.task_type,
            "template": dataset.template,
            "total_images": total,
            "total_items": total,
            "labeled": states["labeled"],
            "pending": states["pending"],
            "negative": states["negative"],
            "total_boxes": 0,
            "total_spans": sum(len(item.spans) for item in records),
            "total_classifications": sum(item.classification_label_id is not None for item in records),
            "class_count": len(dataset.labels),
            "completion": round(100 * complete / total, 2) if total else 0,
            "splits": {split: splits[split] for split in (*SPLITS, "unassigned")},
            "classes": [{"id": label.id, "name": label.name, "objects": objects[label.id], "images": item_counts[label.id]}
                        for label in dataset.labels],
        }

    states = Counter(image.status for image in dataset.images.values())
    splits = Counter(image.split for image in dataset.images.values())
    objects = Counter()
    image_counts: Counter[str] = Counter()
    for image in dataset.images.values():
        identifiers = image_label_ids(dataset, image)
        objects.update(identifiers)
        image_counts.update(set(identifiers))
    total = len(dataset.images)
    complete = states["labeled"] + states["negative"]
    return {
        "task_type": dataset.task_type,
        "template": dataset.template,
        "total_images": total, "labeled": states["labeled"], "pending": states["pending"], "negative": states["negative"],
        "total_boxes": sum(len(image.boxes) for image in dataset.images.values()),
        "total_classifications": sum(image.classification_label_id is not None for image in dataset.images.values()),
        "class_count": len(dataset.labels),
        "completion": round(100 * complete / total, 2) if total else 0,
        "splits": {split: splits[split] for split in (*SPLITS, "unassigned")},
        "classes": [{"id": label.id, "name": label.name, "objects": objects[label.id], "images": image_counts[label.id]}
                    for label in dataset.labels],
    }


def numeric(value: object) -> bool:
    return isinstance(value, (int, float)) and isfinite(value)


def box_iou(first: Box, second: Box) -> float:
    x1 = max(first.x, second.x)
    y1 = max(first.y, second.y)
    x2 = min(first.x + first.width, second.x + second.width)
    y2 = min(first.y + first.height, second.y + second.height)
    if x2 <= x1 or y2 <= y1:
        return 0.0
    intersection = (x2 - x1) * (y2 - y1)
    union = first.width * first.height + second.width * second.height - intersection
    return intersection / union if union > 0 else 0.0


def box_findings(dataset: Dataset, image: Image, label_ids: set[str]) -> tuple[Counter[str], Counter[str]]:
    errors: Counter[str] = Counter()
    warnings: Counter[str] = Counter()
    size_ok = all(isinstance(side, int) and side > 0 for side in (image.width, image.height))
    if not size_ok:
        errors["invalid_image_size"] += 1
    if dataset.task_type == "image_classification":
        if image.status == "labeled" and image.classification_label_id is None:
            errors["labeled_without_class"] += 1
        if image.status == "negative" and image.classification_label_id is not None:
            errors["negative_with_class"] += 1
        if image.classification_label_id is not None and image.classification_label_id not in label_ids:
            errors["invalid_label_reference"] += 1
        return errors, warnings

    if image.status == "labeled" and not image.boxes:
        errors["labeled_without_boxes"] += 1
    if image.status == "negative" and image.boxes:
        errors["negative_with_boxes"] += 1

    seen: set[tuple] = set()
    valid_boxes: list[Box] = []
    for box in image.boxes:
        label_valid = box.project_id == dataset.project_id and box.label_id in label_ids
        if not label_valid:
            errors["invalid_label_reference"] += 1
        coordinates = (box.x, box.y, box.width, box.height)
        if not all(numeric(value) for value in coordinates):
            errors["invalid_coordinates"] += 1
            continue
        if box.width <= 0 or box.height <= 0:
            errors["nonpositive_box"] += 1
            continue
        if size_ok and (box.x < 0 or box.y < 0 or box.x + box.width > image.width or box.y + box.height > image.height):
            errors["box_outside_image"] += 1
            continue
        if box.invalid_polygon:
            errors["invalid_polygon"] += 1
            continue
        if box.points is not None:
            if (
                len(box.points) < 3
                or any(not numeric(px) or not numeric(py) for px, py in box.points)
                or (size_ok and any(px < 0 or py < 0 or px > image.width or py > image.height for px, py in box.points))
                or polygon_area(box.points) <= 0
            ):
                errors["invalid_polygon"] += 1
                continue

        signature = (box.label_id, *coordinates, box.points)
        if signature in seen:
            errors["duplicate_boxes"] += 1
            continue
        seen.add(signature)
        if label_valid:
            if box.width < TINY_BOX_EDGE or box.height < TINY_BOX_EDGE:
                warnings["tiny_box"] += 1
            valid_boxes.append(box)

    for index, first in enumerate(valid_boxes):
        for second in valid_boxes[index + 1:]:
            overlap = box_iou(first, second)
            if first.label_id != second.label_id and overlap >= OVERLAP_DIFFERENT_CLASS_IOU:
                warnings["overlapping_different_classes"] += 1
            elif first.label_id == second.label_id and overlap >= NEAR_DUPLICATE_SAME_CLASS_IOU:
                warnings["near_duplicate_boxes"] += 1
    return errors, warnings


def _similarity_checks(
    dataset: Dataset,
    hashes: list[tuple[Image, str]],
) -> tuple[list[SimilarPair], list[Finding]]:
    pairs: list[SimilarPair] = []
    findings: list[Finding] = []
    for index, (first, first_hash) in enumerate(hashes):
        for second, second_hash in hashes[index + 1:]:
            distance = hamming_distance(first_hash, second_hash)
            if distance > SIMILAR_HAMMING_THRESHOLD:
                continue
            similarity = round(100.0 * (64 - distance) / 64.0, 1)
            cross_split = first.split in SPLITS and second.split in SPLITS and first.split != second.split
            pairs.append(SimilarPair(
                asset_id=first.id, name=first.original_name, split=first.split,
                related_asset_id=second.id, related_name=second.original_name, related_split=second.split,
                distance=distance, similarity=similarity, cross_split=cross_split,
            ))
            findings.append(Finding(
                "similar_images", "warning", False, first.id, first.original_name, 1,
                related_asset_id=second.id, related_name=second.original_name, detail=f"{similarity:.1f}%",
            ))
            if cross_split:
                findings.append(Finding(
                    "cross_split_leakage", "warning", False, first.id, first.original_name, 1,
                    related_asset_id=second.id, related_name=second.original_name,
                    detail=f"{first.split} / {second.split}",
                ))
            if first.status in COMPLETED and second.status in COMPLETED:
                first_sig = (first.status, frozenset(image_label_ids(dataset, first)))
                second_sig = (second.status, frozenset(image_label_ids(dataset, second)))
                if first_sig != second_sig:
                    findings.append(Finding(
                        "inconsistent_similar_labels", "warning", False, first.id, first.original_name, 1,
                        related_asset_id=second.id, related_name=second.original_name,
                    ))
            if len(pairs) >= MAX_SIMILAR_PAIRS:
                return pairs, findings
    return pairs, findings


def _class_distribution_checks(
    dataset: Dataset,
    all_counts: Counter[str],
    has_labeled: bool,
    train_counts: Counter[str],
    eval_counts: Counter[str],
    counts: dict[str, int],
) -> list[Finding]:
    findings: list[Finding] = []
    if not dataset.labels:
        return findings

    if has_labeled:
        for label in dataset.labels:
            if all_counts[label.id] == 0:
                findings.append(Finding("unused_class", "warning", False, label_id=label.id, label_name=label.name, count=0))

    active_counts = [all_counts[label.id] for label in dataset.labels if all_counts[label.id] > 0]
    if len(active_counts) >= 2:
        max_count = max(active_counts)
        for label in dataset.labels:
            label_count = all_counts[label.id]
            if label_count > 0 and max_count / label_count >= IMBALANCE_MIN_RATIO and max_count - label_count >= IMBALANCE_MIN_GAP:
                findings.append(Finding(
                    "class_imbalance", "warning", False,
                    label_id=label.id, label_name=label.name, count=label_count,
                    detail=f"{label_count} / {max_count}",
                ))

    if counts["train"] > 0 and (counts["val"] > 0 or counts["test"] > 0):
        for label in dataset.labels:
            if eval_counts[label.id] > 0 and train_counts[label.id] == 0:
                findings.append(Finding(
                    "class_absent_in_train", "warning", False,
                    label_id=label.id, label_name=label.name, count=eval_counts[label.id],
                ))

    return findings


def _text_ngrams(text: str) -> tuple[str, frozenset[str]]:
    normalized = WHITESPACE_RUN.sub(" ", text).strip().casefold()
    if len(normalized) < 3:
        return normalized, frozenset({normalized} if normalized else set())
    return normalized, frozenset(normalized[i:i + 3] for i in range(len(normalized) - 2))


def _text_similarity_checks(dataset: Dataset) -> tuple[list[SimilarPair], list[Finding]]:
    pairs: list[SimilarPair] = []
    findings: list[Finding] = []
    prepared = [(item, *_text_ngrams(item.content)) for item in dataset.texts.values()]
    for index, (first, first_norm, first_grams) in enumerate(prepared):
        for second, second_norm, second_grams in prepared[index + 1:]:
            if not first_norm or not second_norm:
                continue
            if first_norm == second_norm:
                score = 1.0
            elif len(first_norm) >= 12 and len(second_norm) >= 12 and first_grams and second_grams:
                union = len(first_grams | second_grams)
                score = len(first_grams & second_grams) / union if union else 0.0
            else:
                continue
            if score < TEXT_SIMILARITY_THRESHOLD:
                continue
            similarity = round(score * 100.0, 1)
            cross_split = first.split in SPLITS and second.split in SPLITS and first.split != second.split
            pairs.append(SimilarPair(
                asset_id=first.id, name=first.original_name, split=first.split,
                related_asset_id=second.id, related_name=second.original_name, related_split=second.split,
                distance=round((1.0 - score) * 100), similarity=similarity, cross_split=cross_split,
            ))
            findings.append(Finding(
                "similar_texts", "warning", False, first.id, first.original_name, 1,
                related_asset_id=second.id, related_name=second.original_name, detail=f"{similarity:.1f}%",
            ))
            if cross_split:
                findings.append(Finding(
                    "cross_split_leakage", "warning", False, first.id, first.original_name, 1,
                    related_asset_id=second.id, related_name=second.original_name,
                    detail=f"{first.split} / {second.split}",
                ))
            if first.status in COMPLETED and second.status in COMPLETED:
                first_sig = (first.status, frozenset(text_label_ids(dataset, first)))
                second_sig = (second.status, frozenset(text_label_ids(dataset, second)))
                if first_sig != second_sig:
                    findings.append(Finding(
                        "inconsistent_similar_labels", "warning", False, first.id, first.original_name, 1,
                        related_asset_id=second.id, related_name=second.original_name,
                    ))
            if len(pairs) >= MAX_SIMILAR_PAIRS:
                return pairs, findings
    return pairs, findings


def _text_item_findings(dataset: Dataset, item: TextRecord, label_ids: set[str]) -> tuple[Counter[str], Counter[str]]:
    errors: Counter[str] = Counter()
    warnings: Counter[str] = Counter()
    actual_len = len(item.content)
    if actual_len <= 0 or item.char_count != actual_len:
        errors["invalid_text_content"] += 1
    if dataset.task_type == "text_classification":
        if item.status == "labeled" and item.classification_label_id is None:
            errors["labeled_without_class"] += 1
        if item.status == "negative" and item.classification_label_id is not None:
            errors["negative_with_class"] += 1
        if item.classification_label_id is not None and item.classification_label_id not in label_ids:
            errors["invalid_label_reference"] += 1
        return errors, warnings

    if item.status == "labeled" and not item.spans:
        errors["labeled_without_spans"] += 1
    if item.status == "negative" and item.spans:
        errors["negative_with_spans"] += 1

    seen: set[tuple[str, int, int]] = set()
    valid_spans: list[Span] = []
    for span in item.spans:
        label_valid = span.project_id == dataset.project_id and span.label_id in label_ids
        if not label_valid:
            errors["invalid_label_reference"] += 1
        if span.start < 0 or span.end <= span.start or span.end > actual_len:
            errors["span_out_of_bounds"] += 1
            continue
        signature = (span.label_id, span.start, span.end)
        if signature in seen:
            errors["duplicate_spans"] += 1
            continue
        seen.add(signature)
        if label_valid:
            if not item.content[span.start:span.end].strip():
                warnings["whitespace_span"] += 1
            valid_spans.append(span)

    for index, first in enumerate(valid_spans):
        for second in valid_spans[index + 1:]:
            if first.start < second.end and second.start < first.end and first.label_id != second.label_id:
                warnings["overlapping_different_spans"] += 1
    return errors, warnings


def _review_text_dataset(dataset: Dataset) -> Review:
    included_texts: list[TextRecord] = []
    excluded: list[ExcludedImage] = []
    findings: list[Finding] = []
    counts = dict.fromkeys(SPLITS, 0)
    label_ids = {label.id for label in dataset.labels}
    train_objects = 0
    if dataset.orphan_spans:
        findings.append(Finding("orphan_spans", "error", True, count=dataset.orphan_spans))

    all_counts: Counter[str] = Counter()
    train_counts: Counter[str] = Counter()
    eval_counts: Counter[str] = Counter()
    has_labeled = False

    for item in dataset.texts.values():
        if item.status == "labeled":
            has_labeled = True
        item_labels = text_label_ids(dataset, item)
        all_counts.update(item_labels)

        member = item.status in COMPLETED and item.split in SPLITS
        if member:
            included_texts.append(item)
            counts[item.split] += 1
            (train_counts if item.split == "train" else eval_counts).update(item_labels)
        else:
            reasons = []
            if item.status not in COMPLETED:
                reasons.append("pending_image")
                findings.append(Finding("pending_image", "warning", False, item.id, item.original_name))
            if item.split not in SPLITS:
                reasons.append("unassigned_image")
                findings.append(Finding("unassigned_image", "warning", False, item.id, item.original_name))
            excluded.append(ExcludedImage(item.id, item.original_name, reasons))

        errors, warnings = _text_item_findings(dataset, item, label_ids)
        for code, count in errors.items():
            findings.append(Finding(code, "error", member, item.id, item.original_name, count))
        for code, count in warnings.items():
            findings.append(Finding(code, "warning", False, item.id, item.original_name, count))
        if member and item.split == "train" and item.status == "labeled" and not errors:
            train_objects += 1 if dataset.task_type == "text_classification" else len(item.spans)

    similar_pairs, similarity_findings = _text_similarity_checks(dataset)
    findings.extend(similarity_findings)
    findings.extend(_class_distribution_checks(dataset, all_counts, has_labeled, train_counts, eval_counts, counts))

    for split in ("train", "val"):
        if not counts[split]:
            findings.append(Finding(f"empty_{split}", "error", True))
    if not train_objects:
        findings.append(Finding("train_without_objects", "error", True))
    if not counts["test"]:
        findings.append(Finding("test_split_optional", "info", False))
    return Review(dataset, [], {}, excluded, findings, counts, similar_pairs, included_texts)


def review_dataset(dataset: Dataset, data_directory: Path) -> Review:
    if is_text_task(dataset.task_type):
        return _review_text_dataset(dataset)

    included, excluded, findings = [], [], []
    paths: dict[str, Path] = {}
    hashes: list[tuple[Image, str]] = []
    counts = dict.fromkeys(SPLITS, 0)
    label_ids = {label.id for label in dataset.labels}
    train_objects = 0
    if dataset.orphan_boxes:
        findings.append(Finding("orphan_boxes", "error", True, count=dataset.orphan_boxes))

    all_counts: Counter[str] = Counter()
    train_counts: Counter[str] = Counter()
    eval_counts: Counter[str] = Counter()
    has_labeled = False

    for image in dataset.images.values():
        if image.status == "labeled":
            has_labeled = True
        img_labels = image_label_ids(dataset, image)
        all_counts.update(img_labels)

        member = image.status in COMPLETED and image.split in SPLITS
        if member:
            included.append(image)
            counts[image.split] += 1
            (train_counts if image.split == "train" else eval_counts).update(img_labels)
        else:
            reasons = []
            if image.status not in COMPLETED:
                reasons.append("pending_image")
                findings.append(Finding("pending_image", "warning", False, image.id, image.original_name))
            if image.split not in SPLITS:
                reasons.append("unassigned_image")
                findings.append(Finding("unassigned_image", "warning", False, image.id, image.original_name))
            excluded.append(ExcludedImage(image.id, image.original_name, reasons))

        errors, warnings = box_findings(dataset, image, label_ids)
        resolved_path: Path | None = None
        try:
            path = media_file(data_directory, image.id, image.media_path)
            if not path.is_file() or is_link(path):
                raise FileNotFoundError
            resolved_path = path
            if member:
                paths[image.id] = path
        except (ApiError, OSError):
            errors["missing_media"] += 1

        if resolved_path is not None:
            digest = image.phash if image.phash and PHASH_PATTERN.fullmatch(image.phash) else perceptual_hash_file(resolved_path)
            if digest is not None:
                hashes.append((image, digest))

        for code, count in errors.items():
            findings.append(Finding(code, "error", member, image.id, image.original_name, count))
        for code, count in warnings.items():
            findings.append(Finding(code, "warning", False, image.id, image.original_name, count))
        if member and image.split == "train" and image.status == "labeled" and not errors:
            train_objects += 1 if dataset.task_type == "image_classification" else len(image.boxes)

    similar_pairs, similarity_findings = _similarity_checks(dataset, hashes)
    findings.extend(similarity_findings)
    findings.extend(_class_distribution_checks(dataset, all_counts, has_labeled, train_counts, eval_counts, counts))

    for split in ("train", "val"):
        if not counts[split]:
            findings.append(Finding(f"empty_{split}", "error", True))
    if not train_objects:
        findings.append(Finding("train_without_objects", "error", True))
    if not counts["test"]:
        findings.append(Finding("test_split_optional", "info", False))
    return Review(dataset, included, paths, excluded, findings, counts, similar_pairs)

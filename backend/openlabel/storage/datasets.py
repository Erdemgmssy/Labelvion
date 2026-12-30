from collections import Counter
from dataclasses import dataclass, field
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path
import re
from typing import Literal

from openlabel.api.annotations import polygon_area
from openlabel.api.errors import ApiError
from openlabel.api.projects import project_row
from openlabel.imaging.images import hamming_distance, perceptual_hash_file
from openlabel.storage.database import connect
from openlabel.storage.media import is_link, media_file


SPLITS = ("train", "val", "test")
COMPLETED = ("labeled", "negative")
PHASH_PATTERN = re.compile(r"^[a-f0-9]{16}$")
SIMILAR_HAMMING_THRESHOLD = 6
MAX_SIMILAR_PAIRS = 500
TINY_BOX_EDGE = 3.0
OVERLAP_DIFFERENT_CLASS_IOU = 0.85
NEAR_DUPLICATE_SAME_CLASS_IOU = 0.90
IMBALANCE_MIN_RATIO = 5.0
IMBALANCE_MIN_GAP = 4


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
class Dataset:
    project_id: str
    labels: list[Label]
    images: dict[str, Image]
    orphan_boxes: int
    task_type: str = "object_detection"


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

    @property
    def ready(self) -> bool:
        return not any(issue.blocks_export for issue in self.findings)

    def summary(self) -> dict[str, int]:
        return {
            "similar_pairs": len(self.similar_pairs),
            "cross_split_leaks": sum(pair.cross_split for pair in self.similar_pairs),
            "imbalanced_classes": sum(issue.code in {"class_imbalance", "unused_class", "class_absent_in_train"} for issue in self.findings),
            "inconsistent_annotations": sum(
                issue.code in {"tiny_box", "overlapping_different_classes", "near_duplicate_boxes", "inconsistent_similar_labels"}
                for issue in self.findings
            ),
        }

    def token(self) -> str:
        digest = sha256()
        for item in (self.dataset.project_id, *self.dataset.labels, *self.dataset.images.values(), *self.findings):
            digest.update(repr(item).encode("utf-8"))
            digest.update(b"\0")
        return digest.hexdigest()


def load_dataset(database_path: Path, project_id: str) -> Dataset:
    with connect(database_path, read_only=True, named_rows=True) as connection:
        connection.execute("BEGIN")
        project = project_row(connection, project_id)
        task_type = project["task_type"]
        labels = [Label(**dict(row)) for row in connection.execute(
            "SELECT id, name FROM labels WHERE project_id = ? ORDER BY sort_order, id", (project_id,)
        )]
        classifications: dict[str, str] = {}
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
    return Dataset(project_id, labels, images, orphan_boxes, task_type=task_type)


def image_label_ids(dataset: Dataset, image: Image) -> list[str]:
    if dataset.task_type == "image_classification":
        return [image.classification_label_id] if image.classification_label_id is not None else []
    return [box.label_id for box in image.boxes if box.project_id == dataset.project_id]


def statistics(dataset: Dataset) -> dict:
    states = Counter(image.status for image in dataset.images.values())
    splits = Counter(image.split for image in dataset.images.values())
    objects: Counter[str] = Counter()
    image_counts: Counter[str] = Counter()
    for image in dataset.images.values():
        identifiers = image_label_ids(dataset, image)
        objects.update(identifiers)
        image_counts.update(set(identifiers))
    total = len(dataset.images)
    complete = states["labeled"] + states["negative"]
    return {
        "task_type": dataset.task_type,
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


def _class_distribution_checks(dataset: Dataset, included: list[Image], counts: dict[str, int]) -> list[Finding]:
    findings: list[Finding] = []
    if not dataset.labels:
        return findings

    all_counts: Counter[str] = Counter()
    has_labeled = False
    for image in dataset.images.values():
        if image.status == "labeled":
            has_labeled = True
        all_counts.update(image_label_ids(dataset, image))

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
        train_counts: Counter[str] = Counter()
        eval_counts: Counter[str] = Counter()
        for image in included:
            target = train_counts if image.split == "train" else eval_counts
            target.update(image_label_ids(dataset, image))
        for label in dataset.labels:
            if eval_counts[label.id] > 0 and train_counts[label.id] == 0:
                findings.append(Finding(
                    "class_absent_in_train", "warning", False,
                    label_id=label.id, label_name=label.name, count=eval_counts[label.id],
                ))

    return findings


def review_dataset(dataset: Dataset, data_directory: Path) -> Review:
    included, excluded, findings = [], [], []
    paths: dict[str, Path] = {}
    hashes: list[tuple[Image, str]] = []
    counts = dict.fromkeys(SPLITS, 0)
    label_ids = {label.id for label in dataset.labels}
    train_objects = 0
    if dataset.orphan_boxes:
        findings.append(Finding("orphan_boxes", "error", True, count=dataset.orphan_boxes))

    for image in dataset.images.values():
        member = image.status in COMPLETED and image.split in SPLITS
        if member:
            included.append(image)
            counts[image.split] += 1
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
    findings.extend(_class_distribution_checks(dataset, included, counts))

    for split in ("train", "val"):
        if not counts[split]:
            findings.append(Finding(f"empty_{split}", "error", True))
    if not train_objects:
        findings.append(Finding("train_without_objects", "error", True))
    if not counts["test"]:
        findings.append(Finding("test_split_optional", "info", False))
    return Review(dataset, included, paths, excluded, findings, counts, similar_pairs)

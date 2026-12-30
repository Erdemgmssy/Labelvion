from collections import Counter
from dataclasses import dataclass, field
from hashlib import sha256
from math import isfinite
from pathlib import Path
from typing import Literal

from openlabel.api.errors import ApiError
from openlabel.api.projects import project_row
from openlabel.storage.database import connect
from openlabel.storage.media import media_file, is_link


SPLITS = ("train", "val", "test")
COMPLETED = ("labeled", "negative")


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
    boxes: list[Box] = field(default_factory=list)


@dataclass(frozen=True)
class Dataset:
    project_id: str
    labels: list[Label]
    images: dict[str, Image]
    orphan_boxes: int


@dataclass(frozen=True)
class Finding:
    code: str
    severity: Literal["error", "warning", "info"]
    blocks_export: bool
    asset_id: str | None = None
    name: str | None = None
    count: int = 1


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

    @property
    def ready(self) -> bool:
        return not any(issue.blocks_export for issue in self.findings)

    def token(self) -> str:
        digest = sha256()
        for item in (self.dataset.project_id, *self.dataset.labels, *self.dataset.images.values(), *self.findings):
            digest.update(repr(item).encode("utf-8"))
            digest.update(b"\0")
        return digest.hexdigest()


def load_dataset(database_path: Path, project_id: str) -> Dataset:
    with connect(database_path, read_only=True, named_rows=True) as connection:
        connection.execute("BEGIN")
        project_row(connection, project_id)
        labels = [Label(**dict(row)) for row in connection.execute(
            "SELECT id, name FROM labels WHERE project_id = ? ORDER BY sort_order, id", (project_id,)
        )]
        images = {row["id"]: Image(**dict(row)) for row in connection.execute(
            """SELECT id, original_name, media_path, width, height, status, split, revision
               FROM assets WHERE project_id = ? ORDER BY id""", (project_id,)
        )}
        rows = connection.execute(
            """SELECT b.id, b.project_id, b.asset_id, b.label_id, b.x, b.y, b.width, b.height
               FROM annotations b LEFT JOIN assets a ON a.id = b.asset_id
               WHERE a.project_id = ? OR (b.project_id = ? AND a.id IS NULL) ORDER BY b.id""",
            (project_id, project_id),
        )
        orphan_boxes = 0
        for row in rows:
            fields = dict(row)
            image = images.get(fields.pop("asset_id"))
            if image is None:
                orphan_boxes += 1
            else:
                image.boxes.append(Box(**fields))
    return Dataset(project_id, labels, images, orphan_boxes)


def statistics(dataset: Dataset) -> dict:
    states = Counter(image.status for image in dataset.images.values())
    splits = Counter(image.split for image in dataset.images.values())
    objects: Counter[str] = Counter()
    image_counts: Counter[str] = Counter()
    for image in dataset.images.values():
        identifiers = [box.label_id for box in image.boxes if box.project_id == dataset.project_id]
        objects.update(identifiers)
        image_counts.update(set(identifiers))
    total = len(dataset.images)
    complete = states["labeled"] + states["negative"]
    return {
        "total_images": total, "labeled": states["labeled"], "pending": states["pending"], "negative": states["negative"],
        "total_boxes": sum(len(image.boxes) for image in dataset.images.values()), "class_count": len(dataset.labels),
        "completion": round(100 * complete / total, 2) if total else 0,
        "splits": {split: splits[split] for split in (*SPLITS, "unassigned")},
        "classes": [{"id": label.id, "name": label.name, "objects": objects[label.id], "images": image_counts[label.id]}
                    for label in dataset.labels],
    }


def numeric(value: object) -> bool:
    return isinstance(value, (int, float)) and isfinite(value)


def box_findings(dataset: Dataset, image: Image, label_ids: set[str]) -> Counter[str]:
    issues: Counter[str] = Counter()
    size_ok = all(isinstance(side, int) and side > 0 for side in (image.width, image.height))
    if not size_ok:
        issues["invalid_image_size"] += 1
    if image.status == "labeled" and not image.boxes:
        issues["labeled_without_boxes"] += 1
    if image.status == "negative" and image.boxes:
        issues["negative_with_boxes"] += 1

    seen: set[tuple] = set()
    for box in image.boxes:
        if box.project_id != dataset.project_id or box.label_id not in label_ids:
            issues["invalid_label_reference"] += 1
        coordinates = (box.x, box.y, box.width, box.height)
        if not all(numeric(value) for value in coordinates):
            issues["invalid_coordinates"] += 1
            continue
        if box.width <= 0 or box.height <= 0:
            issues["nonpositive_box"] += 1
        elif size_ok and (box.x < 0 or box.y < 0 or box.x + box.width > image.width or box.y + box.height > image.height):
            issues["box_outside_image"] += 1

        signature = (box.label_id, *coordinates)
        if signature in seen:
            issues["duplicate_boxes"] += 1
        seen.add(signature)
    return issues


def review_dataset(dataset: Dataset, data_directory: Path) -> Review:
    included, excluded, findings = [], [], []
    paths: dict[str, Path] = {}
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

        issues = box_findings(dataset, image, label_ids)
        try:
            path = media_file(data_directory, image.id, image.media_path)
            if not path.is_file() or is_link(path):
                raise FileNotFoundError
            if member:
                paths[image.id] = path
        except (ApiError, OSError):
            issues["missing_media"] += 1
        for code, count in issues.items():
            findings.append(Finding(code, "error", member, image.id, image.original_name, count))
        if member and image.split == "train" and image.status == "labeled" and not issues:
            train_objects += len(image.boxes)

    for split in ("train", "val"):
        if not counts[split]:
            findings.append(Finding(f"empty_{split}", "error", True))
    if not train_objects:
        findings.append(Finding("train_without_objects", "error", True))
    if not counts["test"]:
        findings.append(Finding("test_split_optional", "info", False))
    return Review(dataset, included, paths, excluded, findings, counts)

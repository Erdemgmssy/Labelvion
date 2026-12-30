from contextlib import suppress
import json
from pathlib import Path
from shutil import copyfileobj
from tempfile import TemporaryFile
from typing import BinaryIO, Literal
from zipfile import ZIP_STORED, ZipFile, ZipInfo

from fastapi.responses import StreamingResponse
from starlette.types import Receive, Scope, Send

from openlabel.api.annotations import polygon_area
from openlabel.storage.datasets import Box, Image, Review, SPLITS
from openlabel.storage.media import media_directory


ExportFormat = Literal["yolo", "coco", "yolo_seg", "coco_seg"]


def image_name(image: Image, path: Path) -> str:
    return f"images/{image.split}/{image.id}{path.suffix}"


def yolo_values(box: Box, image: Image) -> tuple[float, float, float, float]:
    return ((box.x + box.width / 2) / image.width, (box.y + box.height / 2) / image.height,
            box.width / image.width, box.height / image.height)


def polygon_vertices(box: Box) -> tuple[tuple[float, float], ...]:
    if box.points is not None:
        return box.points
    return (
        (box.x, box.y),
        (box.x + box.width, box.y),
        (box.x + box.width, box.y + box.height),
        (box.x, box.y + box.height),
    )


def write_yolo(archive: ZipFile, review: Review, *, segmentation: bool = False) -> None:
    names = [label.name for label in review.dataset.labels]
    classes = {label.id: index for index, label in enumerate(review.dataset.labels)}
    yaml = [f"{split}: images/{split}" for split in SPLITS if review.splits[split]]
    yaml.extend([f"nc: {len(names)}", f"names: {json.dumps(names, ensure_ascii=False)}"])
    archive.writestr(ZipInfo("data.yaml"), "\n".join(yaml) + "\n")
    for image in review.included:
        if segmentation:
            rows = [
                f"{classes[box.label_id]} " + " ".join(
                    f"{format(px / image.width, '.15g')} {format(py / image.height, '.15g')}"
                    for px, py in polygon_vertices(box)
                )
                for box in image.boxes
            ]
        else:
            rows = [
                f"{classes[box.label_id]} " + " ".join(format(value, ".15g") for value in yolo_values(box, image))
                for box in image.boxes
            ]
        archive.writestr(ZipInfo(f"labels/{image.split}/{image.id}.txt"), "\n".join(rows) + ("\n" if rows else ""))


def write_coco(archive: ZipFile, review: Review, *, segmentation: bool = False) -> None:
    classes = {label.id: index for index, label in enumerate(review.dataset.labels, 1)}
    categories = [{"id": classes[label.id], "name": label.name} for label in review.dataset.labels]
    datasets = {split: {"images": [], "annotations": [], "categories": categories}
                for split in SPLITS if review.splits[split]}
    annotation_id = 1
    for image_id, image in enumerate(review.included, 1):
        dataset = datasets[image.split]
        dataset["images"].append({"id": image_id, "file_name": image_name(image, review.paths[image.id]),
                                  "width": image.width, "height": image.height})
        for box in image.boxes:
            entry: dict = {
                "id": annotation_id,
                "image_id": image_id,
                "category_id": classes[box.label_id],
                "bbox": [box.x, box.y, box.width, box.height],
                "iscrowd": 0,
            }
            if segmentation:
                vertices = polygon_vertices(box)
                entry["segmentation"] = [[coord for point in vertices for coord in point]]
                entry["area"] = polygon_area(vertices) if box.points is not None else box.width * box.height
            else:
                entry["area"] = box.width * box.height
            dataset["annotations"].append(entry)
            annotation_id += 1
    for split, dataset in datasets.items():
        archive.writestr(ZipInfo(f"annotations/instances_{split}.json"), json.dumps(dataset, ensure_ascii=False, allow_nan=False))


def build_archive(data_directory: Path, review: Review, file_format: ExportFormat) -> BinaryIO:
    temporary = TemporaryFile(mode="w+b", dir=media_directory(data_directory, "tmp"))
    try:
        with ZipFile(temporary, "w", compression=ZIP_STORED) as archive:
            for image in review.included:
                path = review.paths[image.id]
                with path.open("rb") as original, archive.open(image_name(image, path), "w", force_zip64=True) as member:
                    copyfileobj(original, member, length=256 * 1024)
            if file_format in ("yolo", "yolo_seg"):
                write_yolo(archive, review, segmentation=(file_format == "yolo_seg"))
            else:
                write_coco(archive, review, segmentation=(file_format == "coco_seg"))
        temporary.seek(0)
        return temporary
    except BaseException:
        temporary.close()
        raise


class ArchiveDownload(StreamingResponse):
    def __init__(self, stream: BinaryIO, file_format: ExportFormat):
        self.stream = stream
        super().__init__(iter(lambda: stream.read(256 * 1024), b""), media_type="application/zip",
                         headers={"Content-Disposition": f'attachment; filename="openlabel-{file_format}.zip"',
                                  "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            with suppress(OSError):
                self.stream.close()

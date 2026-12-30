from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal
from zipfile import LargeZipFile

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from labelvion.api.errors import ApiError
from labelvion.api.projects import is_text_task
from labelvion.exporters.detection import ArchiveDownload, ExportFormat, build_archive, formats_for_task
from labelvion.storage.datasets import Review, load_dataset, review_dataset, statistics
from labelvion.storage.splits import Plan, apply_split, preview_split


Percentage = Annotated[float, Field(ge=0, le=100, allow_inf_nan=False)]
Token = Annotated[str, Field(min_length=64, max_length=64, pattern=r"^[a-f0-9]+$")]


class SplitRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    action: Literal["preview", "apply"] = "preview"
    train: Percentage = 80
    val: Percentage = 20
    test: Percentage = 0
    seed: int = Field(default=42, ge=0, le=2**32 - 1)
    token: Token | None = None

    def weights(self) -> tuple[int, int, int]:
        train, val, test = (Decimal(str(value)) * 100 for value in (self.train, self.val, self.test))
        if train <= 0 or val <= 0 or train + val + test != 10_000 or any(
            value != value.to_integral_value() for value in (train, val, test)
        ):
            raise ApiError(422, "invalid_split_ratios")
        return int(train), int(val), int(test)


class ExportRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    format: ExportFormat
    token: Token


def export_summary(review: Review) -> dict:
    if is_text_task(review.dataset.task_type):
        return {
            "task_type": review.dataset.task_type,
            "formats": list(formats_for_task(review.dataset.task_type)),
            "ready": review.ready, "token": review.token(), "images": len(review.included_texts),
            "boxes": 0,
            "spans": sum(len(item.spans) for item in review.included_texts),
            "classified": sum(item.classification_label_id is not None for item in review.included_texts),
            "classes": len(review.dataset.labels),
            "negative": sum(item.status == "negative" for item in review.included_texts), "splits": review.splits,
            "excluded": review.excluded, "findings": review.findings,
        }
    return {
        "task_type": review.dataset.task_type,
        "formats": list(formats_for_task(review.dataset.task_type)),
        "ready": review.ready, "token": review.token(), "images": len(review.included),
        "boxes": sum(len(image.boxes) for image in review.included),
        "classified": sum(image.classification_label_id is not None for image in review.included),
        "classes": len(review.dataset.labels),
        "negative": sum(image.status == "negative" for image in review.included), "splits": review.splits,
        "excluded": review.excluded, "findings": review.findings,
    }


def dataset_router(data_directory: Path, database_path: Path) -> APIRouter:
    router = APIRouter(prefix="/api/v1/projects/{project_id}")

    @router.get("/statistics")
    def project_statistics(project_id: str) -> dict:
        return statistics(load_dataset(database_path, project_id))

    @router.get("/quality")
    def quality(project_id: str) -> dict:
        report = review_dataset(load_dataset(database_path, project_id), data_directory)
        return {
            "ready": report.ready,
            "findings": report.findings,
            "similar_pairs": report.similar_pairs,
            "summary": report.summary(),
        }

    @router.post("/splits")
    def splits(project_id: str, request: SplitRequest) -> Plan:
        weights = request.weights()
        if request.action == "preview":
            return preview_split(database_path, project_id, request.seed, weights)
        if request.token is None:
            raise ApiError(422, "split_preview_required")
        return apply_split(database_path, project_id, request.seed, weights, request.token)

    @router.get("/exports/preview")
    def preview_export(project_id: str) -> dict:
        return export_summary(review_dataset(load_dataset(database_path, project_id), data_directory))

    @router.post("/exports", response_class=ArchiveDownload, responses={200: {"content": {"application/zip": {}}}})
    def export(project_id: str, request: ExportRequest) -> ArchiveDownload:
        report = review_dataset(load_dataset(database_path, project_id), data_directory)
        if request.format not in formats_for_task(report.dataset.task_type):
            raise ApiError(422, "incompatible_export_format")
        if report.token() != request.token:
            raise ApiError(409, "export_preview_changed")
        if not report.ready:
            raise ApiError(409, "export_blocked")
        try:
            temporary = build_archive(data_directory, report, request.format)
        except FileNotFoundError as error:
            raise ApiError(409, "export_preview_changed") from error
        except (OSError, LargeZipFile) as error:
            raise ApiError(500, "export_failed") from error
        return ArchiveDownload(temporary, request.format)

    return router

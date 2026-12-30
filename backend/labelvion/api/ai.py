import json
from pathlib import Path
from typing import Any, Literal

import cv2
from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from labelvion.ai.adapters import build_default_registry
from labelvion.ai.engine import InferenceEngine
from labelvion.ai.jobs import AiJob, AiJobManager
from labelvion.ai.manager import ModelManager, default_models_directory
from labelvion.ai.manifest import AiTaskType
from labelvion.ai.runtime import ModelSessionCache, runtime_status
from labelvion.ai.security import MAX_CONFIG_BYTES, MAX_CUSTOM_ONNX_BYTES, MAX_TOKENIZER_BYTES
from labelvion.ai.suggestions import (
    approve_suggestions,
    list_suggestions,
    project_labels_list,
    reject_suggestions,
    store_suggestions,
    update_suggestion,
)
from labelvion.api.annotations import get_asset_row
from labelvion.api.errors import ApiError
from labelvion.api.media import parse_upload
from labelvion.api.projects import is_text_task, project_row
from labelvion.api.texts import get_text_row
from labelvion.storage.database import connect
from labelvion.storage.media import media_file


MAX_BATCH_ITEMS = 500
MAX_CUSTOM_UPLOAD_BODY = MAX_CUSTOM_ONNX_BYTES + MAX_TOKENIZER_BYTES + MAX_CONFIG_BYTES + 2 * 1024 * 1024


class SettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    preferred_device: Literal["auto", "cpu", "directml", "cuda"] | None = None
    max_loaded_models: int | None = Field(default=None, ge=1, le=4)


class DownloadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmed: bool = False


class UnloadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model_id: str | None = None


class PromptPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    points: list[list[float]] | None = None
    point_labels: list[int] | None = None
    box: list[float] | None = None


class PredictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target_type: Literal["asset", "text"]
    target_id: str = Field(min_length=1, max_length=64)
    model_id: str | None = None
    task_override: AiTaskType | None = None
    threshold: float | None = Field(default=None, ge=0.0, le=1.0)
    class_map: dict[str, str] | None = None
    prompt: PromptPayload | None = None
    replace_pending: bool = True


class BatchPredictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target_ids: list[str] | None = Field(default=None, max_length=MAX_BATCH_ITEMS)
    only_pending: bool = True
    model_id: str | None = None
    task_override: AiTaskType | None = None
    threshold: float | None = Field(default=None, ge=0.0, le=1.0)
    class_map: dict[str, str] | None = None
    replace_pending: bool = True


class SuggestionEditRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mapped_label_id: str | None = None
    payload: dict[str, Any] | None = None


class SuggestionActionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    suggestion_ids: list[str] = Field(min_length=1, max_length=200)
    label_override_id: str | None = None


def _project_ai_task(project: dict[str, Any], task_override: AiTaskType | None) -> AiTaskType:
    if task_override is not None:
        if is_text_task(project["task_type"]) and task_override in {"object_detection", "polygon_segmentation", "image_classification"}:
            raise ApiError(422, "wrong_project_task_type")
        if not is_text_task(project["task_type"]) and task_override in {"text_classification", "span_annotation", "sentiment_analysis"}:
            raise ApiError(422, "wrong_project_task_type")
        return task_override
    if project["task_type"] == "text_classification" and project.get("template") == "sentiment_analysis":
        return "sentiment_analysis"
    return project["task_type"]


def create_ai_services(data_directory: Path, database_path: Path, models_directory: Path | None = None) -> dict[str, Any]:
    resolved_models = (models_directory or default_models_directory(data_directory)).resolve()
    cache = ModelSessionCache(max_loaded=1)
    registry = build_default_registry()
    manager = ModelManager(database_path, resolved_models, cache, registry)
    engine = InferenceEngine(manager, cache, registry)
    jobs = AiJobManager(max_workers=2)
    return {
        "cache": cache,
        "registry": registry,
        "manager": manager,
        "engine": engine,
        "jobs": jobs,
        "models_directory": resolved_models,
    }


def ai_router(data_directory: Path, database_path: Path, services: dict[str, Any]) -> APIRouter:
    router = APIRouter(prefix="/api/v1")
    cache: ModelSessionCache = services["cache"]
    registry = services["registry"]
    manager: ModelManager = services["manager"]
    engine: InferenceEngine = services["engine"]
    jobs: AiJobManager = services["jobs"]

    def _run_single_prediction(project_id: str, req: PredictRequest) -> dict[str, Any]:
        with connect(database_path, read_only=True, named_rows=True) as connection:
            project = dict(project_row(connection, project_id))
            labels = project_labels_list(connection, project_id)
            candidate_labels = [item["name"] for item in labels]
            ai_task = _project_ai_task(project, req.task_override)
            if req.target_type == "text":
                if not is_text_task(project["task_type"]):
                    raise ApiError(422, "wrong_project_task_type")
                row = dict(get_text_row(connection, project_id, req.target_id))
                target_revision = row["revision"]
                text_content = row["content"]
                image_path = None
            else:
                if is_text_task(project["task_type"]):
                    raise ApiError(422, "wrong_project_task_type")
                row = dict(get_asset_row(connection, project_id, req.target_id))
                target_revision = row["revision"]
                text_content = None
                image_path = media_file(data_directory, row["id"], row["media_path"])

        chosen_model_id = req.model_id or manager.resolve_default_model_id(ai_task)
        if not chosen_model_id:
            raise ApiError(404, "no_enabled_model_for_task")

        if req.target_type == "text":
            output = engine.predict_text(
                chosen_model_id,
                text_content or "",
                threshold=req.threshold,
                candidate_labels=candidate_labels,
            )
        else:
            assert image_path is not None
            image_bgr = cv2.imread(str(image_path), cv2.IMREAD_COLOR)
            if image_bgr is None:
                raise ApiError(404, "media_missing")
            output = engine.predict_image(
                chosen_model_id,
                image_bgr,
                threshold=req.threshold,
                candidate_labels=candidate_labels,
                prompt=req.prompt.model_dump(exclude_none=True) if req.prompt else None,
            )

        stored = store_suggestions(
            database_path,
            project_id,
            req.target_type,
            req.target_id,
            target_revision,
            output["predictions"],
            class_map=req.class_map,
            replace_pending=req.replace_pending,
        )
        return {
            "suggestions": stored,
            "latency_ms": output["latency_ms"],
            "provider": output["provider"],
            "device": output["device"],
            "fallback_to_cpu": output["fallback_to_cpu"],
            "model_id": output["model_id"],
            "model_version": output["model_version"],
        }

    @router.get("/ai/hardware")
    def get_hardware() -> dict[str, Any]:
        settings = manager.get_settings()
        cache.set_max_loaded(settings["max_loaded_models"])
        status = runtime_status(cache, settings["preferred_device"])
        status["models_directory_name"] = manager.models_directory.name
        return status

    @router.put("/ai/settings")
    def put_settings(data: SettingsUpdate) -> dict[str, Any]:
        updated = manager.update_settings(
            preferred_device=data.preferred_device,
            max_loaded_models=data.max_loaded_models,
        )
        status = runtime_status(cache, updated["preferred_device"])
        return {"settings": updated, "hardware": status}

    @router.post("/ai/unload")
    def post_unload(data: UnloadRequest) -> dict[str, Any]:
        if data.model_id:
            removed = cache.unload(data.model_id)
            return {"unloaded": 1 if removed else 0}
        return {"unloaded": cache.unload_all()}

    @router.get("/ai/adapters")
    def get_adapters() -> list[dict[str, Any]]:
        return registry.list_adapters()

    @router.get("/ai/models")
    def get_models(task_type: AiTaskType | None = None) -> list[dict[str, Any]]:
        return manager.list_models(task_type=task_type)

    @router.get("/ai/models/{model_id}")
    def get_model_detail(model_id: str) -> dict[str, Any]:
        return manager.get_model(model_id)

    @router.get("/ai/models/{model_id}/manifest")
    def get_model_manifest(model_id: str) -> dict[str, Any]:
        return manager.export_manifest(model_id)

    @router.post("/ai/models/{model_id}/download", status_code=202)
    def post_download_model(model_id: str, data: DownloadRequest) -> dict[str, Any]:
        if not data.confirmed:
            raise ApiError(400, "download_confirmation_required")
        entry = manager.get_model(model_id)
        if entry["source"] != "catalog":
            raise ApiError(400, "model_not_downloadable")
        total = int(entry["size_bytes"])

        def task(job: AiJob) -> dict[str, Any]:
            return manager.download_catalog_model(
                model_id,
                confirmed=True,
                cancel_event=job.cancel_event,
                on_progress=lambda done, total_b: jobs.update_progress(job, done, total_b),
            )

        job = jobs.submit("download", task, model_id=model_id, total=total)
        return job.to_dict()

    @router.post("/ai/models/{model_id}/enable")
    def post_enable_model(model_id: str) -> dict[str, Any]:
        return manager.set_enabled(model_id, True)

    @router.post("/ai/models/{model_id}/disable")
    def post_disable_model(model_id: str) -> dict[str, Any]:
        return manager.set_enabled(model_id, False)

    @router.post("/ai/models/{model_id}/default")
    def post_default_model(model_id: str) -> dict[str, Any]:
        return manager.set_default(model_id)

    @router.delete("/ai/models/{model_id}")
    def delete_model(model_id: str) -> dict[str, Any]:
        return manager.delete_model(model_id)

    @router.post("/ai/models/custom", status_code=201)
    async def post_custom_model(request: Request) -> dict[str, Any]:
        form = await parse_upload(request, max_files=3, max_fields=4, max_body=MAX_CUSTOM_UPLOAD_BODY)
        try:
            manifest_raw: str | None = None
            model_file: tuple[str, bytes] | None = None
            tokenizer_file: tuple[str, bytes] | None = None
            config_file: tuple[str, bytes] | None = None
            for key, item in form.multi_items():
                if key == "manifest" and isinstance(item, str):
                    manifest_raw = item
                elif key == "model_file" and isinstance(item, UploadFile):
                    data = await run_in_threadpool(item.file.read, MAX_CUSTOM_ONNX_BYTES + 1)
                    model_file = (item.filename or "", data)
                elif key == "tokenizer_file" and isinstance(item, UploadFile):
                    data = await run_in_threadpool(item.file.read, MAX_TOKENIZER_BYTES + 1)
                    tokenizer_file = (item.filename or "", data)
                elif key == "config_file" and isinstance(item, UploadFile):
                    data = await run_in_threadpool(item.file.read, MAX_CONFIG_BYTES + 1)
                    config_file = (item.filename or "", data)
                else:
                    raise ApiError(400, "invalid_multipart")
            if manifest_raw is None or model_file is None:
                raise ApiError(400, "invalid_multipart")
            try:
                manifest_data = json.loads(manifest_raw)
                if not isinstance(manifest_data, dict):
                    raise ValueError("Manifest must be a JSON object.")
            except ValueError as error:
                raise ApiError(422, "invalid_model_manifest") from error
            return await run_in_threadpool(
                manager.import_custom_model,
                manifest_data=manifest_data,
                model_filename=model_file[0],
                model_bytes=model_file[1],
                tokenizer_filename=tokenizer_file[0] if tokenizer_file else None,
                tokenizer_bytes=tokenizer_file[1] if tokenizer_file else None,
                config_filename=config_file[0] if config_file else None,
                config_bytes=config_file[1] if config_file else None,
            )
        finally:
            await form.close()

    @router.get("/ai/jobs")
    def get_jobs(project_id: str | None = None) -> list[dict[str, Any]]:
        return jobs.list_jobs(project_id=project_id)

    @router.get("/ai/jobs/{job_id}")
    def get_job(job_id: str) -> dict[str, Any]:
        return jobs.get(job_id)

    @router.post("/ai/jobs/{job_id}/cancel")
    def cancel_job(job_id: str) -> dict[str, Any]:
        return jobs.cancel(job_id)

    @router.post("/projects/{project_id}/ai/predict")
    async def post_predict(project_id: str, data: PredictRequest) -> dict[str, Any]:
        return await run_in_threadpool(_run_single_prediction, project_id, data)

    @router.post("/projects/{project_id}/ai/batch", status_code=202)
    def post_batch_predict(project_id: str, data: BatchPredictRequest) -> dict[str, Any]:
        with connect(database_path, read_only=True, named_rows=True) as connection:
            project = dict(project_row(connection, project_id))
            text_mode = is_text_task(project["task_type"])
            ai_task = _project_ai_task(project, data.task_override)
            table = "text_items" if text_mode else "assets"
            if data.target_ids:
                placeholders = ", ".join("?" for _ in data.target_ids)
                rows = connection.execute(
                    f"SELECT id FROM {table} WHERE project_id = ? AND id IN ({placeholders}) ORDER BY rowid DESC",
                    (project_id, *data.target_ids),
                ).fetchall()
            else:
                where = "project_id = ? AND status = 'pending'" if data.only_pending else "project_id = ?"
                rows = connection.execute(
                    f"SELECT id FROM {table} WHERE {where} ORDER BY rowid DESC LIMIT ?",
                    (project_id, MAX_BATCH_ITEMS),
                ).fetchall()
            target_ids = [r["id"] for r in rows]

        chosen_model_id = data.model_id or manager.resolve_default_model_id(ai_task)
        if not chosen_model_id:
            raise ApiError(404, "no_enabled_model_for_task")
        target_type: Literal["asset", "text"] = "text" if text_mode else "asset"

        def batch_task(job: AiJob) -> dict[str, Any]:
            processed = 0
            total_suggestions = 0
            failed = 0
            for tid in target_ids:
                if job.cancel_event.is_set():
                    break
                try:
                    res = _run_single_prediction(
                        project_id,
                        PredictRequest(
                            target_type=target_type,
                            target_id=tid,
                            model_id=chosen_model_id,
                            task_override=data.task_override,
                            threshold=data.threshold,
                            class_map=data.class_map,
                            replace_pending=data.replace_pending,
                        ),
                    )
                    total_suggestions += len(res["suggestions"])
                except ApiError:
                    failed += 1
                processed += 1
                jobs.update_progress(job, processed, len(target_ids))
            return {
                "processed": processed,
                "total": len(target_ids),
                "suggestions_created": total_suggestions,
                "failed": failed,
                "model_id": chosen_model_id,
            }

        job = jobs.submit("inference", batch_task, model_id=chosen_model_id, project_id=project_id, total=len(target_ids))
        return job.to_dict()

    @router.get("/projects/{project_id}/ai/suggestions")
    def get_suggestions(
        project_id: str,
        target_type: Literal["asset", "text"] | None = None,
        target_id: str | None = None,
        status: Literal["pending", "approved", "rejected", "all"] = "pending",
        min_confidence: float | None = Query(default=None, ge=0.0, le=1.0),
    ) -> list[dict[str, Any]]:
        return list_suggestions(
            database_path,
            project_id,
            target_type=target_type,
            target_id=target_id,
            status=status,
            min_confidence=min_confidence,
        )

    @router.patch("/projects/{project_id}/ai/suggestions/{suggestion_id}")
    def patch_suggestion(project_id: str, suggestion_id: str, data: SuggestionEditRequest) -> dict[str, Any]:
        return update_suggestion(
            database_path,
            project_id,
            suggestion_id,
            mapped_label_id=data.mapped_label_id,
            payload=data.payload,
        )

    @router.post("/projects/{project_id}/ai/suggestions/approve")
    def post_approve_suggestions(project_id: str, data: SuggestionActionRequest) -> dict[str, Any]:
        return approve_suggestions(
            database_path,
            project_id,
            data.suggestion_ids,
            label_override_id=data.label_override_id,
        )

    @router.post("/projects/{project_id}/ai/suggestions/reject")
    def post_reject_suggestions(project_id: str, data: SuggestionActionRequest) -> dict[str, Any]:
        return reject_suggestions(database_path, project_id, data.suggestion_ids)

    return router

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
import threading
from typing import Any
from uuid import uuid4

from labelvion.api.errors import ApiError


@dataclass
class AiJob:
    id: str
    kind: str  # "download" | "inference"
    status: str = "queued"  # "queued" | "running" | "completed" | "failed" | "cancelled"
    model_id: str | None = None
    project_id: str | None = None
    done: int = 0
    total: int = 0
    error_code: str | None = None
    result: dict[str, Any] | None = None
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    updated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    cancel_event: threading.Event = field(default_factory=threading.Event, repr=False)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "status": self.status,
            "model_id": self.model_id,
            "project_id": self.project_id,
            "done": self.done,
            "total": self.total,
            "error_code": self.error_code,
            "result": self.result,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


class AiJobManager:
    """Bounded background task runner for model downloads and batch AI inference."""

    def __init__(self, max_workers: int = 2) -> None:
        self._lock = threading.RLock()
        self._jobs: dict[str, AiJob] = {}
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="labelvion-ai")
        self._inference_semaphore = threading.Semaphore(1)

    def submit(
        self,
        kind: str,
        fn: Callable[[AiJob], dict[str, Any]],
        *,
        model_id: str | None = None,
        project_id: str | None = None,
        total: int = 0,
    ) -> AiJob:
        job = AiJob(id=uuid4().hex, kind=kind, model_id=model_id, project_id=project_id, total=total)
        with self._lock:
            # Retain recent 50 jobs in memory by evicting the oldest finished job
            if len(self._jobs) >= 50:
                finished_key = next(
                    (k for k, v in self._jobs.items() if v.status in {"completed", "failed", "cancelled"}),
                    None,
                )
                if finished_key is not None:
                    del self._jobs[finished_key]
            self._jobs[job.id] = job

        def runner() -> None:
            acquired = False
            try:
                if kind == "inference":
                    self._inference_semaphore.acquire()
                    acquired = True
                if job.cancel_event.is_set():
                    self._finish(job, "cancelled")
                    return
                self._update(job, status="running")
                result = fn(job)
                if job.cancel_event.is_set():
                    self._finish(job, "cancelled", result=result)
                else:
                    self._finish(job, "completed", result=result)
            except ApiError as error:
                self._finish(job, "failed", error_code=error.code)
            except MemoryError:
                self._finish(job, "failed", error_code="ai_out_of_memory")
            except RuntimeError as error:
                if str(error) == "download_cancelled":
                    self._finish(job, "cancelled")
                else:
                    self._finish(job, "failed", error_code="ai_job_failed")
            except Exception:
                self._finish(job, "failed", error_code="ai_job_failed")
            finally:
                if acquired:
                    self._inference_semaphore.release()

        self._executor.submit(runner)
        return job

    def update_progress(self, job: AiJob, done: int, total: int | None = None) -> None:
        with self._lock:
            job.done = done
            if total is not None:
                job.total = total
            job.updated_at = datetime.now(timezone.utc).isoformat()

    def _update(self, job: AiJob, *, status: str) -> None:
        with self._lock:
            job.status = status
            job.updated_at = datetime.now(timezone.utc).isoformat()

    def _finish(
        self,
        job: AiJob,
        status: str,
        *,
        result: dict[str, Any] | None = None,
        error_code: str | None = None,
    ) -> None:
        with self._lock:
            job.status = status
            if result is not None:
                job.result = result
            if error_code is not None:
                job.error_code = error_code
            job.updated_at = datetime.now(timezone.utc).isoformat()

    def get(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise ApiError(404, "job_not_found")
            return job.to_dict()

    def list_jobs(self, project_id: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            items = list(self._jobs.values())
            if project_id is not None:
                items = [j for j in items if j.project_id == project_id]
            return [j.to_dict() for j in reversed(items)]

    def cancel(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise ApiError(404, "job_not_found")
            job.cancel_event.set()
            if job.status == "queued":
                job.status = "cancelled"
            job.updated_at = datetime.now(timezone.utc).isoformat()
            return job.to_dict()

    def shutdown(self) -> None:
        with self._lock:
            for job in self._jobs.values():
                job.cancel_event.set()
        self._executor.shutdown(wait=False, cancel_futures=True)

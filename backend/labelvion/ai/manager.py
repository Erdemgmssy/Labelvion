from collections.abc import Callable
from contextlib import contextmanager, suppress
from hashlib import sha256
import ipaddress
import json
import logging
import os
from pathlib import Path
import shutil
import ssl
import sys
import threading
from typing import Any
from urllib.error import URLError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

if sys.platform == "win32":
    import msvcrt
else:  # pragma: no cover - non-Windows fallback
    import fcntl

from pydantic import ValidationError

from labelvion.ai.adapters import AdapterRegistry
from labelvion.ai.catalog import CATALOG_BY_ID, catalog_manifests
from labelvion.ai.manifest import (
    MANIFEST_SCHEMA_VERSION,
    AiTaskType,
    ModelFileSpec,
    ModelManifest,
    ModelTensorSpec,
    safe_relative_filename,
)
from labelvion.ai.runtime import ModelSessionCache
from labelvion.ai.security import (
    MAX_CONFIG_BYTES,
    MAX_CUSTOM_ONNX_BYTES,
    MAX_TOKENIZER_BYTES,
    ensure_contained,
    inspect_onnx_bytes,
    validate_upload_filename,
)
from labelvion.api.errors import ApiError
from labelvion.storage.database import connect, write_transaction


logger = logging.getLogger("uvicorn.error")
DOWNLOAD_CHUNK_BYTES = 256 * 1024
MAX_DOWNLOAD_REDIRECTS = 5
ALLOWED_DOWNLOAD_HOSTS = frozenset({"huggingface.co"})
ALLOWED_DOWNLOAD_SUFFIXES = (".huggingface.co", ".hf.co")


def _is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host.strip("[]"))
        return True
    except ValueError:
        return False


def _is_allowed_download_url(url: str) -> bool:
    """Strictly allow HTTPS downloads from huggingface.co / *.huggingface.co / *.hf.co only.

    Rejects HTTP, userinfo, IP literals, loopback (127.0.0.1, ::1, localhost), and private/reserved hosts.
    """
    parsed = urlparse(url)
    if parsed.scheme != "https":
        return False
    if parsed.username is not None or parsed.password is not None:
        return False
    host = (parsed.hostname or "").lower().rstrip(".")
    if not host or host == "localhost" or host.endswith(".localhost") or _is_ip_literal(host):
        return False
    return host in ALLOWED_DOWNLOAD_HOSTS or any(host.endswith(suffix) for suffix in ALLOWED_DOWNLOAD_SUFFIXES)


class _SafeRedirectHandler(HTTPRedirectHandler):
    def __init__(self, url_validator: Callable[[str], bool] = _is_allowed_download_url) -> None:
        self._redirects = 0
        self._url_validator = url_validator

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self._redirects += 1
        if self._redirects > MAX_DOWNLOAD_REDIRECTS:
            raise ApiError(400, "disallowed_model_url")
        if not self._url_validator(newurl):
            raise ApiError(400, "disallowed_model_url")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def default_models_directory(data_directory: Path) -> Path:
    env_dir = os.getenv("LABELVION_MODELS_DIR") or os.getenv("OPENLABEL_MODELS_DIR")
    if env_dir:
        return Path(env_dir).resolve()
    return (data_directory.resolve().parent / "models").resolve()


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    """Atomically write JSON with flush + fsync + os.replace so crashes never leave torn files."""
    tmp_path = path.with_name(f"{path.name}.{uuid4().hex[:8]}.tmp")
    payload = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
    try:
        with tmp_path.open("xb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        with suppress(OSError):
            tmp_path.unlink(missing_ok=True)
        raise


class ModelManager:
    def __init__(
        self,
        database_path: Path,
        models_directory: Path,
        cache: ModelSessionCache,
        registry: AdapterRegistry,
    ) -> None:
        self.database_path = database_path
        self.models_directory = models_directory.resolve()
        self.cache = cache
        self.registry = registry
        self._locks_guard = threading.Lock()
        self._model_locks: dict[str, threading.Lock] = {}

    def _model_lock(self, model_id: str) -> threading.Lock:
        with self._locks_guard:
            lock = self._model_locks.get(model_id)
            if lock is None:
                lock = threading.Lock()
                self._model_locks[model_id] = lock
            return lock

    @contextmanager
    def _acquire_model_guard(self, model_id: str, *, recovering: bool = False):
        """Acquire both in-process and OS-level cross-process exclusive non-blocking lock."""
        thread_lock = self._model_lock(model_id)
        if not thread_lock.acquire(blocking=False):
            raise ApiError(409, "model_operation_in_progress")
        lock_file = None
        lock_acquired = False
        try:
            root = self.ensure_directory()
            lock_path = ensure_contained(root, root / f".lock-{model_id}.lck")
            lock_file = lock_path.open("a+b")
            lock_file.seek(0, os.SEEK_END)
            if lock_file.tell() == 0:
                lock_file.write(b"\0")
                lock_file.flush()
            lock_file.seek(0)
            try:
                if sys.platform == "win32":
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
                else:  # pragma: no cover
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                lock_acquired = True
            except OSError as error:
                raise ApiError(409, "model_operation_in_progress") from error
            if not recovering:
                self._require_reconciled_model(root, model_id)
            yield
        finally:
            if lock_file is not None:
                if lock_acquired:
                    try:
                        lock_file.seek(0)
                        if sys.platform == "win32":
                            msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
                        else:  # pragma: no cover
                            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
                    except OSError:
                        pass
                lock_file.close()
            thread_lock.release()

    def _journal_path(self, root: Path, model_id: str) -> Path:
        return ensure_contained(root, root / f".swap-journal-{model_id}.json")

    def _require_reconciled_model(self, root: Path, model_id: str) -> None:
        if self._journal_path(root, model_id).exists():
            raise ApiError(409, "model_recovery_required")

    def _verify_model_files(self, directory: Path, row: dict[str, Any] | None) -> None:
        if row is not None:
            manifest = ModelManifest.model_validate_json(row["manifest_json"])
            if any(not ensure_contained(directory, directory / spec.filename).is_file() for spec in manifest.files):
                raise OSError("Model recovery files are incomplete")

    def _read_db_model_row(self, model_id: str) -> dict[str, Any] | None:
        with connect(self.database_path, read_only=True, named_rows=True) as connection:
            row = connection.execute("SELECT * FROM ai_models WHERE id = ?", (model_id,)).fetchone()
            return dict(row) if row is not None else None

    def _restore_db_model_row(self, model_id: str, previous_row: dict[str, Any] | None) -> None:
        with write_transaction(self.database_path) as connection:
            if previous_row is None:
                connection.execute("DELETE FROM ai_models WHERE id = ?", (model_id,))
            else:
                connection.execute(
                    """INSERT INTO ai_models
                       (id, source, name, version, task_type, adapter, enabled, is_default,
                        manifest_json, installed_dir, size_bytes, license, installed_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(id) DO UPDATE SET
                         source = excluded.source,
                         name = excluded.name,
                         version = excluded.version,
                         task_type = excluded.task_type,
                         adapter = excluded.adapter,
                         enabled = excluded.enabled,
                         is_default = excluded.is_default,
                         manifest_json = excluded.manifest_json,
                         installed_dir = excluded.installed_dir,
                         size_bytes = excluded.size_bytes,
                         license = excluded.license,
                         installed_at = excluded.installed_at""",
                    (
                        previous_row["id"],
                        previous_row["source"],
                        previous_row["name"],
                        previous_row["version"],
                        previous_row["task_type"],
                        previous_row["adapter"],
                        previous_row["enabled"],
                        previous_row["is_default"],
                        previous_row["manifest_json"],
                        previous_row["installed_dir"],
                        previous_row["size_bytes"],
                        previous_row["license"],
                        previous_row["installed_at"],
                    ),
                )

    def _swap_model_directory(
        self,
        root: Path,
        staging_dir: Path,
        final_dir: Path,
        manifest: ModelManifest,
        source: str,
        *,
        fault_hook: Callable[[str], None] | None = None,
    ) -> None:
        """Journaled, crash-recoverable directory swap with rollback to previous model + DB row."""
        self.cache.unload(manifest.id)
        had_existing = final_dir.exists()
        previous_row = self._read_db_model_row(manifest.id)
        self._verify_model_files(final_dir, previous_row)
        backup_dir = ensure_contained(root, root / f".backup-{manifest.id}-{uuid4().hex[:12]}") if had_existing else None
        journal_path = self._journal_path(root, manifest.id)
        journal: dict[str, Any] = {
            "schema_version": 1,
            "model_id": manifest.id,
            "source": source,
            "phase": "prepared",
            "final_dir": str(final_dir),
            "staging_dir": str(staging_dir),
            "backup_dir": str(backup_dir) if backup_dir is not None else None,
            "had_existing": had_existing,
            "previous_db_row": previous_row,
        }
        # Write-ahead durable journal BEFORE touching live final_dir
        _atomic_write_json(journal_path, journal)
        try:
            if backup_dir is not None:
                final_dir.replace(backup_dir)
                if fault_hook:
                    fault_hook("after_backup_move")
            staging_dir.replace(final_dir)
            if fault_hook:
                fault_hook("after_staging_move")
            actual_size = sum((final_dir / spec.filename).stat().st_size for spec in manifest.files)
            self._upsert_installed_model(manifest, source, final_dir, actual_size)
            if fault_hook:
                fault_hook("after_db_upsert")
            _atomic_write_json(journal_path, {**journal, "phase": "committed"})
        except Exception:
            try:
                self._recover_single_journal(root, journal_path, manifest.id)
            except Exception:
                logger.warning("Could not reconcile model swap for %s; preserving recovery data.", manifest.id)
            raise
        else:
            try:
                self._recover_single_journal(root, journal_path, manifest.id)
            except Exception:
                logger.warning("Could not clean up committed model swap for %s; preserving journal.", manifest.id)

    def _recover_single_journal(self, root: Path, journal_path: Path, model_id: str) -> None:
        journal = json.loads(journal_path.read_text(encoding="utf-8"))
        if journal.get("schema_version") != 1 or journal.get("model_id") != model_id:
            raise ValueError("Invalid model swap journal")
        phase = journal.get("phase")
        final_dir = ensure_contained(root, Path(journal["final_dir"]))
        staging_raw = journal.get("staging_dir")
        staging_dir = ensure_contained(root, Path(staging_raw)) if staging_raw else None
        backup_raw = journal.get("backup_dir")
        backup_dir = ensure_contained(root, Path(backup_raw)) if backup_raw else None
        if (final_dir != root / model_id or type(journal.get("had_existing")) is not bool
                or (staging_dir is not None and (staging_dir.parent != root or not staging_dir.name.startswith(
                    (f".staging-{model_id}-", f".staging-custom-{model_id}-"))))
                or (backup_dir is not None and (backup_dir.parent != root or not backup_dir.name.startswith(f".backup-{model_id}-")))):
            raise ValueError("Invalid model recovery paths")
        restore_dir = ensure_contained(root, backup_dir.with_name(backup_dir.name + ".restore")) if backup_dir is not None else None

        if phase == "prepared":
            self.cache.unload(model_id)
            previous = journal["previous_db_row"]
            if journal["had_existing"]:
                if backup_dir is not None and backup_dir.is_dir():
                    assert restore_dir is not None
                    self._verify_model_files(backup_dir, previous)
                    if restore_dir.exists():
                        shutil.rmtree(restore_dir)
                    shutil.copytree(backup_dir, restore_dir)
                    if final_dir.exists():
                        shutil.rmtree(final_dir)
                    restore_dir.replace(final_dir)
                elif not (final_dir.is_dir() and staging_dir is not None and staging_dir.is_dir()):
                    raise OSError("Previous model backup is missing")
                self._verify_model_files(final_dir, previous)
            elif final_dir.exists():
                shutil.rmtree(final_dir)
            self._restore_db_model_row(model_id, previous)
            _atomic_write_json(journal_path, {**journal, "phase": "rolled_back"})
        elif phase in {"committed", "rolled_back"}:
            expected = phase == "committed" or journal["had_existing"]
            if final_dir.exists() != expected or (expected and not final_dir.is_dir()):
                raise OSError("Reconciled model directory does not match journal")
            if expected:
                row = self._read_db_model_row(model_id)
                if phase == "committed" and row is None:
                    raise OSError("Committed model database row is missing")
                self._verify_model_files(final_dir, row)
        else:
            raise ValueError("Invalid model swap journal phase")

        for directory in (restore_dir, staging_dir, backup_dir):
            if directory is not None and directory.exists():
                shutil.rmtree(directory)
        journal_path.unlink(missing_ok=True)

    def recover_pending_swaps(self) -> list[str]:
        """Recover any interrupted model swaps left on disk from prior crashes."""
        root = self.ensure_directory()
        recovered: list[str] = []
        for journal_path in sorted(root.glob(".swap-journal-*.json")):
            model_id = journal_path.name.removeprefix(".swap-journal-").removesuffix(".json")
            try:
                with self._acquire_model_guard(model_id, recovering=True):
                    if not journal_path.is_file():
                        continue
                    self._recover_single_journal(root, journal_path, model_id)
                    recovered.append(model_id)
            except ApiError as error:
                if error.code == "model_operation_in_progress":
                    continue
                logger.warning("Could not recover model swap for %s; preserving backup and journal.", model_id)
            except Exception:
                logger.warning("Could not recover model swap for %s; preserving backup and journal.", model_id)
        return recovered

    def ensure_directory(self) -> Path:
        self.models_directory.mkdir(parents=True, exist_ok=True)
        return self.models_directory

    def get_settings(self) -> dict[str, Any]:
        with connect(self.database_path, read_only=True, named_rows=True) as connection:
            row = connection.execute("SELECT preferred_device, max_loaded_models, updated_at FROM ai_settings WHERE id = 1").fetchone()
        if row is None:
            return {"preferred_device": "auto", "max_loaded_models": 1, "updated_at": None}
        return dict(row)

    def update_settings(self, *, preferred_device: str | None = None, max_loaded_models: int | None = None) -> dict[str, Any]:
        current = self.get_settings()
        device = preferred_device if preferred_device is not None else current["preferred_device"]
        limit = max_loaded_models if max_loaded_models is not None else current["max_loaded_models"]
        if device not in {"auto", "cpu", "directml", "cuda"}:
            raise ApiError(422, "invalid_device_preference")
        if not isinstance(limit, int) or not (1 <= limit <= 4):
            raise ApiError(422, "invalid_request")
        with write_transaction(self.database_path) as connection:
            connection.execute(
                """UPDATE ai_settings
                   SET preferred_device = ?, max_loaded_models = ?, updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                   WHERE id = 1""",
                (device, limit),
            )
        self.cache.set_max_loaded(limit)
        if preferred_device is not None and preferred_device != current["preferred_device"]:
            self.cache.unload_all()
        return self.get_settings()

    def _installed_rows(self) -> dict[str, dict[str, Any]]:
        with connect(self.database_path, read_only=True, named_rows=True) as connection:
            rows = connection.execute("SELECT * FROM ai_models ORDER BY installed_at DESC, id").fetchall()
            return {row["id"]: dict(row) for row in rows}

    def list_models(self, task_type: str | None = None) -> list[dict[str, Any]]:
        """Return merged catalog + custom models completely offline."""
        installed = self._installed_rows()
        loaded = set(self.cache.loaded_model_ids())
        items: list[dict[str, Any]] = []
        seen: set[str] = set()

        for manifest in catalog_manifests():
            if task_type is not None and task_type not in manifest.effective_tasks():
                continue
            seen.add(manifest.id)
            row = installed.get(manifest.id)
            installed_ok = row is not None and Path(row["installed_dir"]).is_dir()
            update_available = bool(row is not None and row["version"] != manifest.version)
            items.append(self._serialize_entry(manifest, "catalog", row if installed_ok else None, loaded, update_available))

        for model_id, row in installed.items():
            if model_id in seen:
                continue
            try:
                manifest = ModelManifest.model_validate_json(row["manifest_json"])
            except ValidationError:
                continue
            if task_type is not None and task_type not in manifest.effective_tasks():
                continue
            installed_ok = Path(row["installed_dir"]).is_dir()
            items.append(self._serialize_entry(manifest, row["source"], row if installed_ok else None, loaded, False))

        return items

    def _serialize_entry(
        self,
        manifest: ModelManifest,
        source: str,
        row: dict[str, Any] | None,
        loaded: set[str],
        update_available: bool,
    ) -> dict[str, Any]:
        return {
            "id": manifest.id,
            "source": source,
            "name": manifest.name,
            "version": row["version"] if row else manifest.version,
            "catalog_version": manifest.version,
            "description_en": manifest.description_en,
            "description_tr": manifest.description_tr,
            "task_type": manifest.task_type,
            "supported_tasks": manifest.effective_tasks(),
            "adapter": manifest.adapter,
            "license": manifest.license,
            "weight_license": manifest.weight_license or manifest.license,
            "commercial_use": manifest.commercial_use,
            "model_source": manifest.source,
            "upstream_repo": manifest.upstream_repo,
            "revision": manifest.revision,
            "languages": manifest.languages,
            "classes": manifest.classes,
            "fixed_classes": manifest.fixed_classes,
            "prompt_modes": manifest.prompt_modes,
            "size_bytes": row["size_bytes"] if row else manifest.total_size_bytes(),
            "hardware": manifest.hardware.model_dump(),
            "default_threshold": manifest.postprocessing.confidence_threshold,
            "installed": row is not None,
            "enabled": bool(row["enabled"]) if row else False,
            "is_default": bool(row["is_default"]) if row else False,
            "loaded": manifest.id in loaded,
            "installed_at": row["installed_at"] if row else None,
            "update_available": update_available,
            "manifest": manifest.model_dump(),
        }

    def get_model(self, model_id: str) -> dict[str, Any]:
        for item in self.list_models():
            if item["id"] == model_id:
                return item
        raise ApiError(404, "model_not_found")

    def get_installed_model(self, model_id: str) -> tuple[ModelManifest, Path, dict[str, Any]]:
        self._require_reconciled_model(self.models_directory, model_id)
        with connect(self.database_path, read_only=True, named_rows=True) as connection:
            row = connection.execute("SELECT * FROM ai_models WHERE id = ?", (model_id,)).fetchone()
        if row is None:
            raise ApiError(404, "model_not_installed")
        data = dict(row)
        model_dir = ensure_contained(self.ensure_directory(), Path(data["installed_dir"]))
        if not model_dir.is_dir():
            raise ApiError(404, "model_files_missing")
        manifest = ModelManifest.model_validate_json(data["manifest_json"])
        return manifest, model_dir, data

    def resolve_default_model_id(self, task_type: AiTaskType) -> str | None:
        with connect(self.database_path, read_only=True, named_rows=True) as connection:
            rows = connection.execute(
                "SELECT id, manifest_json, is_default, task_type FROM ai_models WHERE enabled = 1 ORDER BY is_default DESC, installed_at DESC"
            ).fetchall()
        for row in rows:
            try:
                manifest = ModelManifest.model_validate_json(row["manifest_json"])
            except ValidationError:
                continue
            if row["is_default"] and task_type in manifest.effective_tasks():
                return row["id"]
        for row in rows:
            try:
                manifest = ModelManifest.model_validate_json(row["manifest_json"])
            except ValidationError:
                continue
            if task_type in manifest.effective_tasks():
                return row["id"]
        return None

    def resolve_model_paths(self, manifest: ModelManifest, model_dir: Path) -> tuple[dict[str, Path], Path | None, dict[str, Any]]:
        onnx_paths: dict[str, Path] = {}
        tokenizer_path: Path | None = None
        config_data: dict[str, Any] = {}
        for spec in manifest.files:
            file_path = ensure_contained(model_dir, model_dir / spec.filename)
            if not file_path.is_file():
                raise ApiError(404, "model_files_missing")
            if spec.role in {"model", "encoder", "decoder"}:
                onnx_paths[spec.role] = file_path
            elif spec.role == "tokenizer":
                tokenizer_path = file_path
            elif spec.role == "config":
                try:
                    config_data = json.loads(file_path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    config_data = {}
        if not onnx_paths:
            raise ApiError(422, "model_files_missing")
        return onnx_paths, tokenizer_path, config_data

    def _validate_download_url(self, url: str) -> None:
        if not _is_allowed_download_url(url):
            raise ApiError(400, "disallowed_model_url")

    def download_catalog_model(
        self,
        model_id: str,
        *,
        confirmed: bool,
        cancel_event: threading.Event | None = None,
        on_progress: Callable[[int, int], None] | None = None,
        catalog_override: ModelManifest | None = None,
        transport_open: Callable[[Request], Any] | None = None,
        fault_hook: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        if not confirmed:
            raise ApiError(400, "download_confirmation_required")
        manifest = catalog_override or CATALOG_BY_ID.get(model_id)
        if manifest is None:
            raise ApiError(404, "model_not_found")

        # Validate URLs strictly in production (when no test transport is injected).
        if transport_open is None:
            for spec in manifest.files:
                if not spec.url:
                    raise ApiError(422, "model_download_url_missing")
                self._validate_download_url(spec.url)

        with self._acquire_model_guard(manifest.id):
            root = self.ensure_directory()
            staging_dir = ensure_contained(root, root / f".staging-{manifest.id}-{uuid4().hex[:12]}")
            final_dir = ensure_contained(root, root / manifest.id)
            staging_dir.mkdir(parents=True, exist_ok=True)

            total_bytes = max(1, manifest.total_size_bytes())
            downloaded_bytes = 0
            try:
                for spec in manifest.files:
                    if cancel_event and cancel_event.is_set():
                        raise RuntimeError("download_cancelled")
                    if not spec.url:
                        raise ApiError(422, "model_download_url_missing")
                    if transport_open is None:
                        self._validate_download_url(spec.url)
                    dest = ensure_contained(staging_dir, staging_dir / spec.filename)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    part = dest.with_name(dest.name + ".part")
                    hasher = sha256()
                    req = Request(spec.url, headers={"User-Agent": "Labelvion/1.0 (local-model-manager)"})
                    max_file_bytes = spec.size_bytes + 1024 * 1024 if spec.size_bytes > 0 else MAX_CUSTOM_ONNX_BYTES
                    file_bytes = 0
                    try:
                        if transport_open is None:
                            opener = build_opener(_SafeRedirectHandler())
                            ctx = opener.open(req, timeout=60)
                        else:
                            ctx = transport_open(req)
                        with ctx as response, part.open("wb") as out:
                            final_url = response.geturl() if hasattr(response, "geturl") else spec.url
                            if transport_open is None and not _is_allowed_download_url(final_url):
                                raise ApiError(400, "disallowed_model_url")
                            while True:
                                if cancel_event and cancel_event.is_set():
                                    raise RuntimeError("download_cancelled")
                                chunk = response.read(DOWNLOAD_CHUNK_BYTES)
                                if not chunk:
                                    break
                                file_bytes += len(chunk)
                                if file_bytes > max_file_bytes:
                                    raise ApiError(413, "model_download_size_exceeded")
                                out.write(chunk)
                                hasher.update(chunk)
                                downloaded_bytes += len(chunk)
                                if on_progress:
                                    on_progress(downloaded_bytes, total_bytes)
                    except ApiError:
                        raise
                    except ssl.SSLError as error:
                        host = (urlparse(spec.url).hostname or "unknown")
                        logger.warning("Model download TLS error for %s (host=%s): %s", manifest.id, host, type(error).__name__)
                        raise ApiError(503, "model_download_tls_error") from error
                    except (URLError, TimeoutError, OSError) as error:
                        reason = getattr(error, "reason", None)
                        host = (urlparse(spec.url).hostname or "unknown")
                        if isinstance(reason, ssl.SSLError):
                            logger.warning("Model download TLS error for %s (host=%s): %s", manifest.id, host, type(reason).__name__)
                            raise ApiError(503, "model_download_tls_error") from error
                        logger.warning(
                            "Model download network error for %s (host=%s): %s (%s)",
                            manifest.id,
                            host,
                            type(error).__name__,
                            type(reason).__name__ if reason is not None else "no_reason",
                        )
                        raise ApiError(503, "model_download_network_error") from error
                    actual_digest = hasher.hexdigest()
                    if spec.sha256 and actual_digest != spec.sha256.lower():
                        raise ApiError(422, "model_checksum_mismatch")
                    part.replace(dest)

                manifest_file = ensure_contained(staging_dir, staging_dir / "manifest.json")
                manifest_file.write_text(manifest.model_dump_json(indent=2), encoding="utf-8")

                self._swap_model_directory(root, staging_dir, final_dir, manifest, "catalog", fault_hook=fault_hook)
                return self.get_model(manifest.id)
            except Exception:
                if not self._journal_path(root, manifest.id).exists():
                    shutil.rmtree(staging_dir, ignore_errors=True)
                raise

    def _upsert_installed_model(self, manifest: ModelManifest, source: str, model_dir: Path, size_bytes: int) -> None:
        with write_transaction(self.database_path) as connection:
            has_default = connection.execute(
                "SELECT 1 FROM ai_models WHERE task_type = ? AND is_default = 1 LIMIT 1",
                (manifest.task_type,),
            ).fetchone()
            is_default = 0 if has_default is not None else 1
            connection.execute(
                """INSERT INTO ai_models
                   (id, source, name, version, task_type, adapter, enabled, is_default, manifest_json, installed_dir, size_bytes, license)
                   VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET
                     name = excluded.name,
                     version = excluded.version,
                     task_type = excluded.task_type,
                     adapter = excluded.adapter,
                     manifest_json = excluded.manifest_json,
                     installed_dir = excluded.installed_dir,
                     size_bytes = excluded.size_bytes,
                     license = excluded.license,
                     installed_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')""",
                (
                    manifest.id,
                    source,
                    manifest.name,
                    manifest.version,
                    manifest.task_type,
                    manifest.adapter,
                    is_default,
                    manifest.model_dump_json(),
                    str(model_dir),
                    size_bytes,
                    manifest.license,
                ),
            )

    def set_enabled(self, model_id: str, enabled: bool) -> dict[str, Any]:
        with self._acquire_model_guard(model_id), write_transaction(self.database_path) as connection:
            row = connection.execute("SELECT id FROM ai_models WHERE id = ?", (model_id,)).fetchone()
            if row is None:
                raise ApiError(404, "model_not_installed")
            connection.execute("UPDATE ai_models SET enabled = ? WHERE id = ?", (1 if enabled else 0, model_id))
        if not enabled:
            self.cache.unload(model_id)
        return self.get_model(model_id)

    def set_default(self, model_id: str) -> dict[str, Any]:
        with self._acquire_model_guard(model_id), write_transaction(self.database_path) as connection:
            row = connection.execute("SELECT id, task_type FROM ai_models WHERE id = ?", (model_id,)).fetchone()
            if row is None:
                raise ApiError(404, "model_not_installed")
            connection.execute("UPDATE ai_models SET is_default = 0 WHERE task_type = ?", (row["task_type"],))
            connection.execute("UPDATE ai_models SET is_default = 1, enabled = 1 WHERE id = ?", (model_id,))
        return self.get_model(model_id)

    def delete_model(self, model_id: str) -> dict[str, Any]:
        with self._acquire_model_guard(model_id):
            self.cache.unload(model_id)
            with write_transaction(self.database_path) as connection:
                row = connection.execute("SELECT installed_dir FROM ai_models WHERE id = ?", (model_id,)).fetchone()
                if row is None:
                    raise ApiError(404, "model_not_installed")
                installed_dir = Path(row["installed_dir"])
                connection.execute("DELETE FROM ai_models WHERE id = ?", (model_id,))
            root = self.ensure_directory()
            try:
                contained = ensure_contained(root, installed_dir)
                if contained.is_dir():
                    shutil.rmtree(contained)
            except ApiError:
                logger.warning("Skipped deleting model directory outside managed models root.")
            return {"deleted": model_id}

    def export_manifest(self, model_id: str) -> dict[str, Any]:
        entry = self.get_model(model_id)
        return entry["manifest"]

    def import_custom_model(
        self,
        *,
        manifest_data: dict[str, Any],
        model_filename: str,
        model_bytes: bytes,
        tokenizer_filename: str | None = None,
        tokenizer_bytes: bytes | None = None,
        config_filename: str | None = None,
        config_bytes: bytes | None = None,
    ) -> dict[str, Any]:
        """Validate security, adapter compatibility, and test inference before registering a custom ONNX model."""
        if len(model_bytes) > MAX_CUSTOM_ONNX_BYTES:
            raise ApiError(413, "model_file_too_large")
        clean_model_name = validate_upload_filename(model_filename, frozenset({".onnx"}))
        # Strict security validation: valid ONNX protobuf, standard ops only, NO external data references
        inspect_onnx_bytes(model_bytes, allow_external_data=False)

        files: list[ModelFileSpec] = [
            ModelFileSpec(
                filename=safe_relative_filename(clean_model_name),
                role="model",
                size_bytes=len(model_bytes),
                sha256=sha256(model_bytes).hexdigest(),
            )
        ]

        clean_tok_name: str | None = None
        if tokenizer_bytes is not None and tokenizer_filename:
            if len(tokenizer_bytes) > MAX_TOKENIZER_BYTES:
                raise ApiError(413, "model_file_too_large")
            clean_tok_name = validate_upload_filename(tokenizer_filename, frozenset({".json"}))
            try:
                json.loads(tokenizer_bytes.decode("utf-8"))
            except (UnicodeDecodeError, ValueError) as error:
                raise ApiError(422, "invalid_tokenizer_file") from error
            files.append(
                ModelFileSpec(
                    filename=safe_relative_filename(clean_tok_name),
                    role="tokenizer",
                    size_bytes=len(tokenizer_bytes),
                    sha256=sha256(tokenizer_bytes).hexdigest(),
                )
            )

        clean_cfg_name: str | None = None
        parsed_cfg: dict[str, Any] = {}
        if config_bytes is not None and config_filename:
            if len(config_bytes) > MAX_CONFIG_BYTES:
                raise ApiError(413, "model_file_too_large")
            clean_cfg_name = validate_upload_filename(config_filename, frozenset({".json"}))
            try:
                parsed_cfg = json.loads(config_bytes.decode("utf-8"))
                if not isinstance(parsed_cfg, dict):
                    raise ValueError("Config JSON must be an object.")
            except (UnicodeDecodeError, ValueError) as error:
                raise ApiError(422, "invalid_config_file") from error
            files.append(
                ModelFileSpec(
                    filename=safe_relative_filename(clean_cfg_name),
                    role="config",
                    size_bytes=len(config_bytes),
                    sha256=sha256(config_bytes).hexdigest(),
                )
            )

        payload = dict(manifest_data)
        payload.setdefault("schema_version", MANIFEST_SCHEMA_VERSION)
        payload.setdefault("source", "local-custom-onnx")
        payload.setdefault("license", "Custom / User-provided")
        payload["files"] = [spec.model_dump() for spec in files]
        try:
            manifest = ModelManifest.model_validate(payload)
        except ValidationError as error:
            raise ApiError(422, "invalid_model_manifest") from error

        if manifest.id in CATALOG_BY_ID:
            raise ApiError(409, "model_id_reserved")

        adapter = self.registry.get(manifest.adapter)
        if adapter is None:
            raise ApiError(422, "unknown_model_adapter")
        if not adapter.supports_task(manifest.task_type):
            raise ApiError(422, "adapter_task_mismatch")
        if adapter.requires_tokenizer and clean_tok_name is None:
            raise ApiError(422, "tokenizer_required")

        with self._acquire_model_guard(manifest.id):
            root = self.ensure_directory()
            staging_dir = ensure_contained(root, root / f".staging-custom-{manifest.id}-{uuid4().hex[:12]}")
            final_dir = ensure_contained(root, root / manifest.id)
            staging_dir.mkdir(parents=True, exist_ok=True)
            try:
                model_path = ensure_contained(staging_dir, staging_dir / clean_model_name)
                model_path.write_bytes(model_bytes)
                tok_path: Path | None = None
                if clean_tok_name and tokenizer_bytes is not None:
                    tok_path = ensure_contained(staging_dir, staging_dir / clean_tok_name)
                    tok_path.write_bytes(tokenizer_bytes)
                if clean_cfg_name and config_bytes is not None:
                    cfg_path = ensure_contained(staging_dir, staging_dir / clean_cfg_name)
                    cfg_path.write_bytes(config_bytes)

                # Controlled test inference in an isolated temporary cache before committing
                temp_cache = ModelSessionCache(max_loaded=1)
                settings = self.get_settings()
                try:
                    bundle = temp_cache.load(
                        f"validate-{manifest.id}",
                        {"model": model_path},
                        tokenizer_path=tok_path,
                        config_data=parsed_cfg,
                        preferred_device=settings["preferred_device"],
                    )
                    validation = adapter.validate_and_test(manifest, bundle)
                except RuntimeError as error:
                    if str(error) in {"ai_runtime_unavailable", "tokenizers_unavailable"}:
                        raise ApiError(503, str(error)) from error
                    raise ApiError(422, "invalid_onnx_file") from error
                except Exception as error:
                    raise ApiError(422, "invalid_onnx_file") from error
                finally:
                    temp_cache.unload_all()

                if not validation.valid:
                    raise ApiError(422, validation.error_code or "incompatible_model_io")

                manifest = manifest.model_copy(
                    update={
                        "tensors": ModelTensorSpec(
                            inputs=[item["name"] for item in validation.inputs],
                            outputs=[item["name"] for item in validation.outputs],
                        )
                    }
                )
                manifest_file = ensure_contained(staging_dir, staging_dir / "manifest.json")
                manifest_file.write_text(manifest.model_dump_json(indent=2), encoding="utf-8")

                self._swap_model_directory(root, staging_dir, final_dir, manifest, "custom")
                return {
                    "model": self.get_model(manifest.id),
                    "validation": {
                        "valid": validation.valid,
                        "inputs": validation.inputs,
                        "outputs": validation.outputs,
                        "provider": validation.provider,
                        "latency_ms": validation.latency_ms,
                        "sample_count": validation.sample_count,
                    },
                }
            except Exception:
                if not self._journal_path(root, manifest.id).exists():
                    shutil.rmtree(staging_dir, ignore_errors=True)
                raise

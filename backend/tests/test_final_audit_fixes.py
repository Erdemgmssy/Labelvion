"""Regression tests for the 3 remaining blockers in FINAL_AUDIT_VERIFICATION.md."""
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import cv2
from fastapi.testclient import TestClient
import numpy as np
import pytest

from labelvion.ai import manager as manager_module
from labelvion.ai.adapters import PredictionItem
from labelvion.ai.manifest import ModelFileSpec, ModelManifest
from labelvion.ai.suggestions import store_suggestions
from labelvion.api.errors import ApiError
from labelvion.main import create_app
from tests.onnx_helpers import build_constant_classifier_onnx


HEADERS = {"Origin": "http://127.0.0.1", "X-Labelvion-Client": "web"}


def _png_bytes() -> bytes:
    img = np.full((64, 64, 3), (40, 90, 140), dtype=np.uint8)
    ok, buf = cv2.imencode(".png", img)
    assert ok
    return bytes(buf)


class _MemResponse(io.BytesIO):
    def __init__(self, data: bytes, url: str = "https://huggingface.co/test/model.onnx") -> None:
        super().__init__(data)
        self._url = url

    def geturl(self) -> str:
        return self._url

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()


def test_classification_rejects_multiple_alternatives_and_missing_ids(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    db_path = data_dir / "openlabel.sqlite3"
    app = create_app(data_dir, models_directory=tmp_path / "models")
    with TestClient(app, base_url="http://127.0.0.1") as client:
        # 1. Image classification: approving 2 alternative suggestions together MUST fail with 422
        img_proj = client.post("/api/v1/projects", json={"name": "ImgClsMulti", "task_type": "image_classification"}, headers=HEADERS).json()
        ipid = img_proj["id"]
        lbl_cat = client.post(f"/api/v1/projects/{ipid}/labels", json={"name": "cat"}, headers=HEADERS).json()
        client.post(f"/api/v1/projects/{ipid}/labels", json={"name": "dog"}, headers=HEADERS)
        aid = client.post(
            f"/api/v1/projects/{ipid}/assets",
            headers=HEADERS,
            files=[("files", ("pet.png", _png_bytes(), "image/png"))],
        ).json()[0]["asset_id"]

        img_sugs = store_suggestions(
            db_path, ipid, "asset", aid, 0,
            [
                PredictionItem("image_classification", "cat", 0.72, {"class_index": 0}, "mobilenet", "1.0"),
                PredictionItem("image_classification", "dog", 0.25, {"class_index": 1}, "mobilenet", "1.0"),
            ],
        )
        r_multi_img = client.post(
            f"/api/v1/projects/{ipid}/ai/suggestions/approve",
            headers=HEADERS,
            json={"suggestion_ids": [img_sugs[0]["id"], img_sugs[1]["id"]]},
        )
        assert r_multi_img.status_code == 422
        assert r_multi_img.json()["code"] == "multiple_classification_suggestions"
        # Neither suggestion may be marked approved, and asset remains unlabeled
        assert client.get(f"/api/v1/projects/{ipid}/assets/{aid}").json()["status"] == "pending"
        still_pending_img = client.get(f"/api/v1/projects/{ipid}/ai/suggestions?status=pending").json()
        assert len(still_pending_img) == 2

        # Missing/nonexistent suggestion ID mixed with a valid ID MUST fail with 404 atomically
        r_missing = client.post(
            f"/api/v1/projects/{ipid}/ai/suggestions/approve",
            headers=HEADERS,
            json={"suggestion_ids": [img_sugs[0]["id"], "nonexistent-id-123"]},
        )
        assert r_missing.status_code == 404
        assert r_missing.json()["code"] == "suggestion_not_found"
        assert len(client.get(f"/api/v1/projects/{ipid}/ai/suggestions?status=pending").json()) == 2

        # Approving exactly 1 suggestion succeeds and leaves the unapplied alternative pending
        r_one_img = client.post(
            f"/api/v1/projects/{ipid}/ai/suggestions/approve",
            headers=HEADERS,
            json={"suggestion_ids": [img_sugs[0]["id"]]},
        )
        assert r_one_img.status_code == 200
        assert client.get(f"/api/v1/projects/{ipid}/assets/{aid}").json()["classification_label_id"] == lbl_cat["id"]
        rem_img = client.get(f"/api/v1/projects/{ipid}/ai/suggestions?status=pending").json()
        assert [s["id"] for s in rem_img] == [img_sugs[1]["id"]]

        # 2. Text classification: approving 2 alternative suggestions together MUST fail with 422
        txt_proj = client.post("/api/v1/projects", json={"name": "TxtClsMulti", "task_type": "text_classification"}, headers=HEADERS).json()
        tpid = txt_proj["id"]
        client.post(f"/api/v1/projects/{tpid}/labels", json={"name": "tech"}, headers=HEADERS)
        client.post(f"/api/v1/projects/{tpid}/labels", json={"name": "sports"}, headers=HEADERS)
        client.post(
            f"/api/v1/projects/{tpid}/texts",
            headers=HEADERS,
            files=[("files", ("doc.txt", "Local AI software".encode("utf-8"), "text/plain"))],
        )
        tid = client.get(f"/api/v1/projects/{tpid}/texts").json()["items"][0]["id"]

        txt_sugs = store_suggestions(
            db_path, tpid, "text", tid, 0,
            [
                PredictionItem("text_classification", "tech", 0.65, {"mode": "zero_shot_nli"}, "minilm", "1.0"),
                PredictionItem("text_classification", "sports", 0.30, {"mode": "zero_shot_nli"}, "minilm", "1.0"),
            ],
        )
        r_multi_txt = client.post(
            f"/api/v1/projects/{tpid}/ai/suggestions/approve",
            headers=HEADERS,
            json={"suggestion_ids": [txt_sugs[0]["id"], txt_sugs[1]["id"]]},
        )
        assert r_multi_txt.status_code == 422
        assert r_multi_txt.json()["code"] == "multiple_classification_suggestions"
        assert client.get(f"/api/v1/projects/{tpid}/texts/{tid}").json()["status"] == "pending"
        assert len(client.get(f"/api/v1/projects/{tpid}/ai/suggestions?status=pending").json()) == 2


def test_cross_process_model_lock_blocks_concurrent_operations(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    models_dir = tmp_path / "models"
    models_dir.mkdir(parents=True, exist_ok=True)
    app = create_app(data_dir, models_directory=models_dir)
    payload = build_constant_classifier_onnx(size=32)
    manifest = ModelManifest(
        id="xproc-model",
        name="Cross Proc Model",
        version="1.0.0",
        task_type="image_classification",
        adapter="image_classifier",
        license="MIT",
        source="https://huggingface.co",
        files=[
            ModelFileSpec(
                filename="model.onnx",
                role="model",
                url="https://huggingface.co/test/model.onnx",
                size_bytes=len(payload),
                sha256=sha256(payload).hexdigest(),
            )
        ],
    )
    ready_file = tmp_path / "lock_held.flag"
    holder_code = f"""
import msvcrt, sys, time
from pathlib import Path
p = Path(r"{models_dir / '.lock-xproc-model.lck'}")
f = p.open("a+b")
f.seek(0, 2)
if f.tell() == 0:
    f.write(b"\\0")
    f.flush()
f.seek(0)
msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
Path(r"{ready_file}").write_text("LOCKED", encoding="utf-8")
time.sleep(15)
"""
    with TestClient(app, base_url="http://127.0.0.1"):
        proc = subprocess.Popen([sys.executable, "-c", holder_code])
        try:
            deadline = time.time() + 5.0
            while not ready_file.exists() and time.time() < deadline:
                time.sleep(0.05)
            assert ready_file.exists(), "Child process failed to acquire OS file lock"

            manager = app.state.ai_services["manager"]
            # Download from this DIFFERENT process MUST be rejected with 409!
            try:
                manager.download_catalog_model(
                    "xproc-model",
                    confirmed=True,
                    catalog_override=manifest,
                    transport_open=lambda _req: _MemResponse(payload),
                )
                assert False, "Expected 409 model_operation_in_progress from cross-process lock"
            except ApiError as err:
                assert err.status == 409
                assert err.code == "model_operation_in_progress"

            # Delete from this DIFFERENT process MUST also be rejected with 409!
            try:
                manager.delete_model("xproc-model")
                assert False, "Expected 409 model_operation_in_progress on delete"
            except ApiError as err:
                assert err.status == 409
                assert err.code == "model_operation_in_progress"
        finally:
            proc.kill()
            proc.wait(timeout=5)

        # After real OS process kill, kernel releases lock automatically -> download now succeeds!
        deadline = time.monotonic() + 5
        while True:
            try:
                installed = manager.download_catalog_model(
                    "xproc-model", confirmed=True, catalog_override=manifest, transport_open=lambda _req: _MemResponse(payload),
                )
                break
            except ApiError as error:
                # Windows can finish releasing kernel file handles after WaitForSingleObject has signaled.
                if error.code != "model_operation_in_progress" or time.monotonic() >= deadline:
                    raise
                time.sleep(0.05)
        assert installed["installed"] is True


def test_real_process_kill_during_model_swap_recovers_on_restart(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    models_dir = tmp_path / "models"
    payload_v1 = build_constant_classifier_onnx(logits=(1.0, 0.0, 0.0), size=32)
    payload_v2 = build_constant_classifier_onnx(logits=(0.0, 2.0, 0.0), size=32)
    model_file = models_dir / "kill-swap" / "model.onnx"

    m_v1 = ModelManifest(
        id="kill-swap",
        name="Kill Swap",
        version="1.0.0",
        task_type="image_classification",
        adapter="image_classifier",
        license="MIT",
        source="https://huggingface.co",
        files=[ModelFileSpec(filename="model.onnx", role="model", url="https://huggingface.co/test/v1.onnx", size_bytes=len(payload_v1), sha256=sha256(payload_v1).hexdigest())],
    )
    m_v2 = m_v1.model_copy(
        update={
            "version": "2.0.0",
            "files": [ModelFileSpec(filename="model.onnx", role="model", url="https://huggingface.co/test/v2.onnx", size_bytes=len(payload_v2), sha256=sha256(payload_v2).hexdigest())],
        }
    )

    # Seed v1
    app0 = create_app(data_dir, models_directory=models_dir)
    with TestClient(app0, base_url="http://127.0.0.1"):
        app0.state.ai_services["manager"].download_catalog_model(
            "kill-swap", confirmed=True, catalog_override=m_v1, transport_open=lambda _req: _MemResponse(payload_v1),
        )
    assert model_file.read_bytes() == payload_v1

    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])}
    # Exercise REAL process kill (TerminateProcess) at all 3 critical windows!
    for pause_phase in ("after_backup_move", "after_staging_move", "after_db_upsert"):
        ready_file = tmp_path / f"ready_{pause_phase}.flag"
        worker_script = tmp_path / f"worker_{pause_phase}.py"
        worker_script.write_text(
            f"""
import io, time
from pathlib import Path
from labelvion.ai.manifest import ModelManifest
from labelvion.main import create_app
from labelvion.storage.database import migrate

data_dir = Path(r"{data_dir}")
models_dir = Path(r"{models_dir}")
migrate(data_dir / "openlabel.sqlite3")
app = create_app(data_dir, models_directory=models_dir)
m_v2 = ModelManifest.model_validate_json(r'''{m_v2.model_dump_json()}''')
payload_v2 = bytes.fromhex("{payload_v2.hex()}")

class MemResp(io.BytesIO):
    def geturl(self): return "https://huggingface.co/test/v2.onnx"
    def __enter__(self): return self
    def __exit__(self, *a): self.close()

def hook(phase):
    if phase == "{pause_phase}":
        Path(r"{ready_file}").write_text(phase, encoding="utf-8")
        time.sleep(30)

app.state.ai_services["manager"].download_catalog_model(
    "kill-swap",
    confirmed=True,
    catalog_override=m_v2,
    transport_open=lambda _req: MemResp(payload_v2),
    fault_hook=hook,
)
""",
            encoding="utf-8",
        )
        proc = subprocess.Popen([sys.executable, str(worker_script)], env=env)
        try:
            deadline = time.time() + 10.0
            while not ready_file.exists() and time.time() < deadline:
                time.sleep(0.05)
            assert ready_file.exists(), f"Worker did not reach {pause_phase}"
            # REAL hard kill of the OS process!
            proc.kill()
            proc.wait(timeout=5)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)

        # Restart app -> lifespan MUST run recover_pending_swaps() and reconcile back to v1!
        app_recovered = create_app(data_dir, models_directory=models_dir)
        with TestClient(app_recovered, base_url="http://127.0.0.1"):
            assert model_file.read_bytes() == payload_v1, f"Model file corrupt after kill at {pause_phase}"
            assert app_recovered.state.ai_services["manager"].get_model("kill-swap")["version"] == "1.0.0"
            assert not list(models_dir.glob(".swap-journal-*.json"))
            assert not list(models_dir.glob(".backup-*"))
            assert not list(models_dir.glob(".staging-*"))


def test_recovery_failure_preserves_backup_and_journal(tmp_path: Path, monkeypatch) -> None:
    data_dir = tmp_path / "data"
    models_dir = tmp_path / "models"
    models_dir.mkdir(parents=True, exist_ok=True)
    app = create_app(data_dir, models_directory=models_dir)
    with TestClient(app, base_url="http://127.0.0.1"):
        manager = app.state.ai_services["manager"]
        backup_dir = models_dir / ".backup-keepme-abc"
        backup_dir.mkdir(parents=True)
        (backup_dir / "model.onnx").write_bytes(b"precious-v1")
        journal_path = models_dir / ".swap-journal-keepme.json"
        journal_path.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "model_id": "keepme",
                    "source": "catalog",
                    "phase": "prepared",
                    "final_dir": str(models_dir / "keepme"),
                    "staging_dir": None,
                    "backup_dir": str(backup_dir),
                    "had_existing": True,
                    "previous_db_row": None,
                }
            ),
            encoding="utf-8",
        )

        def boom(*_args, **_kwargs):
            raise OSError("Simulated recovery failure")

        monkeypatch.setattr(manager, "_restore_db_model_row", boom)
        recovered = manager.recover_pending_swaps()
        assert recovered == []
        # Backup AND journal MUST be preserved when recovery fails!
        assert journal_path.is_file()
    assert (backup_dir / "model.onnx").read_bytes() == b"precious-v1"


@pytest.mark.parametrize("rollback_fails", [False, True])
def test_failed_committed_journal_rolls_back_or_preserves_recovery(tmp_path, monkeypatch, rollback_fails):
    data_dir, models_dir = tmp_path / "data", tmp_path / "models"
    model_id = "commit-write-failure"
    model_file = models_dir / model_id / "model.onnx"
    journal_path = models_dir / f".swap-journal-{model_id}.json"
    old_model = build_constant_classifier_onnx(logits=(1.0, 0.0, 0.0), size=32)
    new_model = build_constant_classifier_onnx(logits=(0.0, 2.0, 0.0), size=32)

    def manifest(version, model):
        return ModelManifest(
            id=model_id, name="Journal Test", version=version, task_type="image_classification",
            adapter="image_classifier", license="MIT", source="https://huggingface.co",
            files=[ModelFileSpec(filename="model.onnx", role="model", url="https://huggingface.co/test/model.onnx",
                                 size_bytes=len(model), sha256=sha256(model).hexdigest())],
        )

    app = create_app(data_dir, models_directory=models_dir)
    with TestClient(app, base_url="http://127.0.0.1"):
        manager = app.state.ai_services["manager"]

        def install(version, model):
            return manager.download_catalog_model(
                model_id, confirmed=True, catalog_override=manifest(version, model),
                transport_open=lambda request: _MemResponse(model),
            )

        install("1.0.0", old_model)
        write_json = manager_module._atomic_write_json

        def fail_commit(path, journal):
            if journal["phase"] == "committed":
                assert json.loads(path.read_text(encoding="utf-8"))["phase"] == "prepared"
                raise OSError("simulated commit journal write failure")
            write_json(path, journal)

        def fail_restore(*args):
            raise OSError("simulated database recovery failure")

        with monkeypatch.context() as patch:
            patch.setattr(manager_module, "_atomic_write_json", fail_commit)
            if rollback_fails:
                patch.setattr(manager, "_restore_db_model_row", fail_restore)
            with pytest.raises(OSError, match="simulated commit journal write failure"):
                install("2.0.0", new_model)

            if rollback_fails:
                saved_journal = journal_path.read_bytes()
                [backup] = models_dir.glob(".backup-*")
                assert (backup / "model.onnx").read_bytes() == old_model
                for operation in (lambda: install("2.0.0", new_model), lambda: manager.delete_model(model_id),
                                  lambda: manager.set_enabled(model_id, False), lambda: manager.get_installed_model(model_id)):
                    with pytest.raises(ApiError, match="model_recovery_required"):
                        operation()
                assert journal_path.read_bytes() == saved_journal
                assert (backup / "model.onnx").read_bytes() == old_model
            else:
                assert not journal_path.exists()
                assert manager.get_model(model_id)["version"] == "1.0.0"
            assert model_file.read_bytes() == old_model

    restarted = create_app(data_dir, models_directory=models_dir)
    with TestClient(restarted, base_url="http://127.0.0.1"):
        manager = restarted.state.ai_services["manager"]
        assert manager.get_model(model_id)["version"] == "1.0.0"
        assert model_file.read_bytes() == old_model
        assert not journal_path.exists() and not list(models_dir.glob(".backup-*"))

from pathlib import Path
import sqlite3

from fastapi.testclient import TestClient

from openlabel.ai.adapters import AdapterRegistry, AdapterValidationResult, ModelAdapter, build_default_registry
from openlabel.ai.catalog import READY_CATALOG
from openlabel.ai.manifest import ModelManifest
from openlabel.ai.runtime import LoadedModelBundle, ModelSessionCache, resolve_providers, runtime_status
from openlabel.main import create_app
from openlabel.storage import database


HEADERS = {"Origin": "http://127.0.0.1", "X-OpenLabel-Client": "web"}


def test_migration_v5_to_v6_preserves_existing_projects(tmp_path: Path) -> None:
    db_path = tmp_path / "upgrade.sqlite3"
    # Apply migrations 001..005 to simulate an existing Stage 7 database
    migrations_dir = database.MIGRATIONS
    with database.connect(db_path) as conn:
        conn.execute("PRAGMA foreign_keys = OFF")
        for ver in range(1, 6):
            sql_file = next(migrations_dir.glob(f"{ver:03d}_*.sql"))
            conn.executescript(sql_file.read_text(encoding="utf-8"))
            conn.execute(f"PRAGMA user_version = {ver}")
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute(
            "INSERT INTO projects (id, name, task_type) VALUES ('p1', 'Legacy Vision', 'object_detection')"
        )
        conn.execute(
            "INSERT INTO projects (id, name, task_type, template) VALUES ('p2', 'Legacy Sentiment', 'text_classification', 'sentiment_analysis')"
        )
        conn.execute(
            "INSERT INTO text_items (id, project_id, original_name, content, content_digest, char_count) VALUES ('t1', 'p2', 'a.txt', 'Harika ürün', 'abc123', 11)"
        )

    # Run Stage 8 migration to v6
    database.migrate(db_path)

    with database.connect(db_path, read_only=True, named_rows=True) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 6
        projects = {row["id"]: row["name"] for row in conn.execute("SELECT id, name FROM projects")}
        assert projects == {"p1": "Legacy Vision", "p2": "Legacy Sentiment"}
        assert conn.execute("SELECT content FROM text_items WHERE id = 't1'").fetchone()["content"] == "Harika ürün"
        settings = conn.execute("SELECT preferred_device, max_loaded_models FROM ai_settings WHERE id = 1").fetchone()
        assert settings["preferred_device"] == "auto"
        assert settings["max_loaded_models"] == 1
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert {"ai_models", "ai_settings", "ai_suggestions"} <= tables


def test_ready_catalog_licenses_hashes_and_offline_listing(tmp_path: Path) -> None:
    assert len(READY_CATALOG) == 7
    tasks = {m.task_type for m in READY_CATALOG}
    assert tasks == {
        "object_detection",
        "polygon_segmentation",
        "image_classification",
        "text_classification",
        "span_annotation",
        "sentiment_analysis",
    }
    for manifest in READY_CATALOG:
        assert manifest.commercial_use is True
        assert manifest.license in {"Apache-2.0", "MIT", "AFL-3.0"}
        assert manifest.revision is not None and len(manifest.revision) == 40
        assert manifest.files, f"{manifest.id} must define files"
        for spec in manifest.files:
            assert spec.sha256 is not None and len(spec.sha256) == 64
            assert spec.size_bytes > 0
            assert spec.url and spec.url.startswith("https://huggingface.co/")

    app = create_app(tmp_path / "data", models_directory=tmp_path / "models")
    with TestClient(app, base_url="http://127.0.0.1") as client:
        res = client.get("/api/v1/ai/models")
        assert res.status_code == 200
        models = res.json()
        assert len(models) == 7
        assert all(not item["installed"] for item in models)
        # Write guard still enforced on AI routes
        forbidden = client.put("/api/v1/ai/settings", json={"preferred_device": "cpu"})
        assert forbidden.status_code == 403
        assert forbidden.json() == {"code": "write_forbidden"}


def test_provider_resolution_and_cpu_fallback() -> None:
    providers, device, fallback = resolve_providers("cuda", ["CPUExecutionProvider"])
    assert providers == ["CPUExecutionProvider"]
    assert device == "cpu"
    assert fallback is True

    providers, device, fallback = resolve_providers("directml", ["DmlExecutionProvider", "CPUExecutionProvider"])
    assert providers == ["DmlExecutionProvider", "CPUExecutionProvider"]
    assert device == "directml"
    assert fallback is False

    providers, device, fallback = resolve_providers("auto", ["CUDAExecutionProvider", "CPUExecutionProvider"])
    assert providers == ["CUDAExecutionProvider", "CPUExecutionProvider"]
    assert device == "cuda"
    assert fallback is False

    cache = ModelSessionCache(max_loaded=1)
    status = runtime_status(cache, "auto")
    assert status["ort_available"] is True
    assert status["tokenizers_available"] is True
    assert "CPUExecutionProvider" in status["available_providers"]


def test_adapter_registry_extensibility() -> None:
    registry = build_default_registry()
    ids = {item["id"] for item in registry.list_adapters()}
    assert {
        "rtdetr_det",
        "yolo_det",
        "image_classifier",
        "sam_segment",
        "zero_shot_nli",
        "sequence_classifier",
        "token_ner",
    } <= ids

    class FutureDummyAdapter(ModelAdapter):
        adapter_id = "future_custom_arch"
        display_name = "Future Custom Arch"
        supported_tasks = frozenset({"object_detection"})

        def validate_and_test(self, manifest: ModelManifest, bundle: LoadedModelBundle) -> AdapterValidationResult:
            return AdapterValidationResult(valid=True)

    registry.register(FutureDummyAdapter())
    assert registry.get("future_custom_arch") is not None
    assert registry.get("future_custom_arch").supports_task("object_detection")

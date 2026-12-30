CREATE TABLE ai_models (
    id TEXT PRIMARY KEY,
    source TEXT NOT NULL CHECK (source IN ('catalog', 'custom')),
    name TEXT NOT NULL,
    version TEXT NOT NULL,
    task_type TEXT NOT NULL CHECK (task_type IN (
        'object_detection',
        'polygon_segmentation',
        'image_classification',
        'text_classification',
        'span_annotation',
        'sentiment_analysis'
    )),
    adapter TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    is_default INTEGER NOT NULL DEFAULT 0 CHECK (is_default IN (0, 1)),
    manifest_json TEXT NOT NULL,
    installed_dir TEXT NOT NULL,
    size_bytes INTEGER NOT NULL DEFAULT 0 CHECK (size_bytes >= 0),
    license TEXT NOT NULL,
    installed_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX idx_ai_models_task_enabled ON ai_models (task_type, enabled);

CREATE TABLE ai_settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    preferred_device TEXT NOT NULL DEFAULT 'auto' CHECK (preferred_device IN ('auto', 'cpu', 'directml', 'cuda')),
    max_loaded_models INTEGER NOT NULL DEFAULT 1 CHECK (max_loaded_models BETWEEN 1 AND 4),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

INSERT INTO ai_settings (id, preferred_device, max_loaded_models) VALUES (1, 'auto', 1);

CREATE TABLE ai_suggestions (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    target_type TEXT NOT NULL CHECK (target_type IN ('asset', 'text')),
    target_id TEXT NOT NULL,
    target_revision INTEGER NOT NULL CHECK (target_revision >= 0),
    task_type TEXT NOT NULL CHECK (task_type IN (
        'object_detection',
        'polygon_segmentation',
        'image_classification',
        'text_classification',
        'span_annotation',
        'sentiment_analysis'
    )),
    model_id TEXT NOT NULL,
    model_version TEXT NOT NULL,
    suggested_label TEXT NOT NULL,
    mapped_label_id TEXT REFERENCES labels(id) ON DELETE SET NULL,
    confidence REAL NOT NULL CHECK (confidence >= 0.0 AND confidence <= 1.0),
    payload_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected')),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX idx_ai_suggestions_target ON ai_suggestions (project_id, target_type, target_id, status);
CREATE INDEX idx_ai_suggestions_project_status ON ai_suggestions (project_id, status);

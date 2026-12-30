CREATE TABLE projects_new (
    id TEXT PRIMARY KEY NOT NULL,
    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    task_type TEXT NOT NULL DEFAULT 'object_detection' CHECK (task_type IN ('object_detection', 'image_classification')),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

INSERT INTO projects_new (id, name, task_type, created_at)
SELECT id, name, task_type, created_at FROM projects;

DROP TABLE projects;
ALTER TABLE projects_new RENAME TO projects;

CREATE TABLE asset_classifications (
    project_id TEXT NOT NULL,
    asset_id TEXT NOT NULL,
    label_id TEXT NOT NULL,
    PRIMARY KEY (project_id, asset_id, label_id),
    FOREIGN KEY (project_id, asset_id) REFERENCES assets (project_id, id) ON DELETE CASCADE,
    FOREIGN KEY (project_id, label_id) REFERENCES labels (project_id, id)
);

CREATE INDEX classifications_by_label ON asset_classifications (project_id, label_id);

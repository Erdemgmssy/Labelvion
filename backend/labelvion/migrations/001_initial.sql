CREATE TABLE projects (
    id TEXT PRIMARY KEY NOT NULL,
    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    task_type TEXT NOT NULL DEFAULT 'object_detection' CHECK (task_type = 'object_detection'),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE TABLE labels (
    id TEXT PRIMARY KEY NOT NULL,
    project_id TEXT NOT NULL REFERENCES projects (id),
    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    sort_order INTEGER NOT NULL CHECK (sort_order >= 0),
    UNIQUE (project_id, id),
    UNIQUE (project_id, name),
    UNIQUE (project_id, sort_order)
);

CREATE TABLE assets (
    id TEXT PRIMARY KEY NOT NULL,
    project_id TEXT NOT NULL REFERENCES projects (id),
    original_name TEXT NOT NULL,
    media_path TEXT NOT NULL UNIQUE,
    content_digest TEXT NOT NULL,
    width INTEGER NOT NULL CHECK (width > 0),
    height INTEGER NOT NULL CHECK (height > 0),
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'labeled', 'negative')),
    split TEXT NOT NULL DEFAULT 'unassigned' CHECK (split IN ('unassigned', 'train', 'val', 'test')),
    revision INTEGER NOT NULL DEFAULT 0 CHECK (revision >= 0),
    UNIQUE (project_id, id),
    UNIQUE (project_id, content_digest)
);

CREATE TABLE annotations (
    id TEXT PRIMARY KEY NOT NULL,
    project_id TEXT NOT NULL,
    asset_id TEXT NOT NULL,
    label_id TEXT NOT NULL,
    x REAL NOT NULL CHECK (x >= 0),
    y REAL NOT NULL CHECK (y >= 0),
    width REAL NOT NULL CHECK (width > 0),
    height REAL NOT NULL CHECK (height > 0),
    FOREIGN KEY (project_id, asset_id) REFERENCES assets (project_id, id),
    FOREIGN KEY (project_id, label_id) REFERENCES labels (project_id, id)
);

CREATE INDEX annotations_by_asset ON annotations (project_id, asset_id);
CREATE INDEX annotations_by_label ON annotations (project_id, label_id);

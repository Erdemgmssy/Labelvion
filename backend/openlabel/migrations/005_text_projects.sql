CREATE TABLE projects_new (
    id TEXT PRIMARY KEY NOT NULL,
    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    task_type TEXT NOT NULL DEFAULT 'object_detection'
        CHECK (task_type IN ('object_detection', 'image_classification', 'text_classification', 'span_annotation')),
    template TEXT DEFAULT NULL
        CHECK (template IS NULL OR template IN ('sentiment_analysis')),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

INSERT INTO projects_new (id, name, task_type, created_at)
SELECT id, name, task_type, created_at FROM projects;

DROP TABLE projects;
ALTER TABLE projects_new RENAME TO projects;

CREATE TABLE text_items (
    id TEXT PRIMARY KEY NOT NULL,
    project_id TEXT NOT NULL REFERENCES projects (id),
    original_name TEXT NOT NULL,
    source_row INTEGER DEFAULT NULL,
    content TEXT NOT NULL CHECK (length(content) > 0),
    char_count INTEGER NOT NULL CHECK (char_count > 0),
    content_digest TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'labeled', 'negative')),
    split TEXT NOT NULL DEFAULT 'unassigned' CHECK (split IN ('unassigned', 'train', 'val', 'test')),
    revision INTEGER NOT NULL DEFAULT 0 CHECK (revision >= 0),
    UNIQUE (project_id, id),
    UNIQUE (project_id, content_digest)
);

CREATE INDEX text_items_by_project ON text_items (project_id, status, split);

CREATE TABLE text_classifications (
    project_id TEXT NOT NULL,
    text_id TEXT NOT NULL,
    label_id TEXT NOT NULL,
    PRIMARY KEY (project_id, text_id, label_id),
    FOREIGN KEY (project_id, text_id) REFERENCES text_items (project_id, id) ON DELETE CASCADE,
    FOREIGN KEY (project_id, label_id) REFERENCES labels (project_id, id)
);

CREATE INDEX text_classifications_by_label ON text_classifications (project_id, label_id);

CREATE TABLE text_spans (
    id TEXT PRIMARY KEY NOT NULL,
    project_id TEXT NOT NULL,
    text_id TEXT NOT NULL,
    label_id TEXT NOT NULL,
    start_offset INTEGER NOT NULL CHECK (start_offset >= 0),
    end_offset INTEGER NOT NULL CHECK (end_offset > start_offset),
    FOREIGN KEY (project_id, text_id) REFERENCES text_items (project_id, id) ON DELETE CASCADE,
    FOREIGN KEY (project_id, label_id) REFERENCES labels (project_id, id)
);

CREATE INDEX text_spans_by_text ON text_spans (project_id, text_id);
CREATE INDEX text_spans_by_label ON text_spans (project_id, label_id);

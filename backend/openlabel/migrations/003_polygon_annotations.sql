CREATE TABLE annotation_polygons (
    annotation_id TEXT PRIMARY KEY NOT NULL REFERENCES annotations (id) ON DELETE CASCADE,
    points_json TEXT NOT NULL CHECK (json_valid(points_json))
);

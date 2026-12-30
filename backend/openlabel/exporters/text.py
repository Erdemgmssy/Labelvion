import csv
from io import StringIO
import json
from zipfile import ZipFile, ZipInfo

from openlabel.storage.datasets import Review


FORMULA_TRIGGERS = ("=", "+", "-", "@", "\t", "\r")
OPENLABEL_JSON_SCHEMA_VERSION = "1.0"
OPENLABEL_JSON_FORMAT = "openlabel.text.v1"


def sanitize_csv_cell(value: object) -> str:
    if value is None:
        return ""
    text = str(value)
    if not text:
        return ""
    stripped = text.lstrip(" \t\r\n")
    if text[0] in FORMULA_TRIGGERS or (stripped and stripped[0] in FORMULA_TRIGGERS):
        return f"'{text}"
    return text


def write_text_csv(archive: ZipFile, review: Review) -> None:
    classes_by_id = {label.id: (index, label.name) for index, label in enumerate(review.dataset.labels)}
    classes_json = [
        {"id": label.id, "index": index, "name": label.name}
        for index, label in enumerate(review.dataset.labels)
    ]
    archive.writestr(ZipInfo("classes.json"), json.dumps(classes_json, ensure_ascii=False, indent=2))

    if review.dataset.task_type == "text_classification":
        buffer = StringIO()
        writer = csv.writer(buffer, lineterminator="\n")
        writer.writerow(["id", "original_name", "source_row", "split", "status", "class_id", "class_name", "text"])
        for item in review.included_texts:
            label_id = item.classification_label_id
            class_index, class_name = classes_by_id[label_id] if label_id is not None else ("", "")
            writer.writerow([
                item.id,
                sanitize_csv_cell(item.original_name),
                "" if item.source_row is None else item.source_row,
                item.split,
                item.status,
                class_index,
                sanitize_csv_cell(class_name),
                sanitize_csv_cell(item.content),
            ])
        archive.writestr(ZipInfo("dataset.csv"), buffer.getvalue())
        return

    texts_buf = StringIO()
    texts_writer = csv.writer(texts_buf, lineterminator="\n")
    texts_writer.writerow(["id", "original_name", "source_row", "split", "status", "char_count", "text"])

    spans_buf = StringIO()
    spans_writer = csv.writer(spans_buf, lineterminator="\n")
    spans_writer.writerow(["text_id", "span_id", "split", "label_id", "label_name", "start", "end", "span_text"])

    for item in review.included_texts:
        texts_writer.writerow([
            item.id,
            sanitize_csv_cell(item.original_name),
            "" if item.source_row is None else item.source_row,
            item.split,
            item.status,
            item.char_count,
            sanitize_csv_cell(item.content),
        ])
        for span in item.spans:
            class_index, class_name = classes_by_id[span.label_id]
            spans_writer.writerow([
                item.id,
                span.id,
                item.split,
                class_index,
                sanitize_csv_cell(class_name),
                span.start,
                span.end,
                sanitize_csv_cell(item.content[span.start:span.end]),
            ])

    archive.writestr(ZipInfo("texts.csv"), texts_buf.getvalue())
    archive.writestr(ZipInfo("spans.csv"), spans_buf.getvalue())


def write_openlabel_json(archive: ZipFile, review: Review) -> None:
    classes_by_id = {label.id: (index, label.name) for index, label in enumerate(review.dataset.labels)}
    items_payload = []
    for item in review.included_texts:
        entry: dict = {
            "id": item.id,
            "original_name": item.original_name,
            "source_row": item.source_row,
            "split": item.split,
            "status": item.status,
            "char_count": item.char_count,
            "text": item.content,
        }
        if review.dataset.task_type == "text_classification":
            if item.classification_label_id is not None:
                class_index, class_name = classes_by_id[item.classification_label_id]
                entry["classification"] = {
                    "label_id": item.classification_label_id,
                    "class_index": class_index,
                    "label_name": class_name,
                }
            else:
                entry["classification"] = None
        else:
            entry["spans"] = [
                {
                    "id": span.id,
                    "label_id": span.label_id,
                    "class_index": classes_by_id[span.label_id][0],
                    "label_name": classes_by_id[span.label_id][1],
                    "start": span.start,
                    "end": span.end,
                    "text": item.content[span.start:span.end],
                }
                for span in item.spans
            ]
        items_payload.append(entry)

    document = {
        "schema_version": OPENLABEL_JSON_SCHEMA_VERSION,
        "format": OPENLABEL_JSON_FORMAT,
        "offset_unit": "unicode_code_point",
        "line_endings": "lf",
        "project": {
            "id": review.dataset.project_id,
            "name": review.dataset.project_name,
            "task_type": review.dataset.task_type,
            "template": review.dataset.template,
        },
        "classes": [
            {"id": label.id, "index": index, "name": label.name}
            for index, label in enumerate(review.dataset.labels)
        ],
        "splits": review.splits,
        "items": items_payload,
    }
    archive.writestr(
        ZipInfo("openlabel.json"),
        json.dumps(document, ensure_ascii=False, allow_nan=False, indent=2),
    )

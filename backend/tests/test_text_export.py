import asyncio
import csv
from io import BytesIO, StringIO
import json
from zipfile import ZipFile

from labelvion.exporters.text import sanitize_csv_cell
from test_stage2 import PROJECTS, WRITE, client_for
from test_text_import import text_file


def test_csv_formula_injection_sanitizer():
    for dangerous in ("=SUM(A1:A2)", "+cmd|' /C calc'!A0", "-1+2", "@HYPERLINK(\"http://x\")", "\t=1", "  =2+2", "\r+1"):
        cleaned = sanitize_csv_cell(dangerous)
        assert cleaned.startswith("'") and cleaned[1:] == dangerous
    for safe in ("Normal metin", "Merhaba 🌱", "12345", ""):
        assert sanitize_csv_cell(safe) == safe


def test_text_classification_and_span_exports_csv_and_openlabel_json(tmp_path):
    async def run():
        async with client_for(tmp_path) as client:
            # 1. Sentiment classification project with formula-injection payloads
            p1 = (await client.post(
                PROJECTS, headers=WRITE,
                json={"name": "Duygu Dışa Aktarma", "task_type": "text_classification", "template": "sentiment_analysis"},
            )).json()["id"]
            path1 = f"{PROJECTS}/{p1}"
            labels1 = {l["name"]: l["id"] for l in (await client.get(f"{path1}/labels")).json()}

            rows = "\n".join([
                "=SUM(A1:A2) tehlikeli formül yorumu",
                "+cmd|'/C calc'!A0 ikinci örnek",
                "Harika hizmet ve hızlı teslimat 🌱",
                "Bekleyen satır dışarıda kalmalı",
            ]).encode("utf-8")
            assert (await client.post(f"{path1}/texts", headers=WRITE, data={"txt_mode": "lines"},
                                      files=[text_file("=tehlike.txt", rows)])).status_code == 200
            items1 = (await client.get(f"{path1}/texts")).json()["items"]
            by_text1 = {item["preview"]: item["id"] for item in items1}
            t_eq = next(i for p, i in by_text1.items() if p.startswith("=SUM"))
            t_plus = next(i for p, i in by_text1.items() if p.startswith("+cmd"))
            t_norm = next(i for p, i in by_text1.items() if p.startswith("Harika"))

            assert (await client.put(f"{path1}/texts/{t_eq}/annotation-set", headers=WRITE, json={
                "classification_label_id": labels1["Negative"], "spans": [], "status": "labeled", "split": "train", "base_revision": 0,
            })).status_code == 200
            assert (await client.put(f"{path1}/texts/{t_plus}/annotation-set", headers=WRITE, json={
                "classification_label_id": labels1["Positive"], "spans": [], "status": "labeled", "split": "val", "base_revision": 0,
            })).status_code == 200
            assert (await client.put(f"{path1}/texts/{t_norm}/annotation-set", headers=WRITE, json={
                "classification_label_id": None, "spans": [], "status": "negative", "split": "test", "base_revision": 0,
            })).status_code == 200

            preview1 = (await client.get(f"{path1}/exports/preview")).json()
            assert preview1["ready"] is True
            assert preview1["formats"] == ["csv_text", "openlabel_json"]
            assert preview1["images"] == 3 and preview1["classified"] == 2 and preview1["negative"] == 1
            assert len(preview1["excluded"]) == 1

            # Reject vision format on text project.
            wrong = await client.post(f"{path1}/exports", headers=WRITE, json={"format": "yolo", "token": preview1["token"]})
            assert (wrong.status_code, wrong.json()) == (422, {"code": "incompatible_export_format"})

            # Export CSV & verify formula neutralization.
            csv_res = await client.post(f"{path1}/exports", headers=WRITE, json={"format": "csv_text", "token": preview1["token"]})
            assert csv_res.status_code == 200, csv_res.text
            with ZipFile(BytesIO(csv_res.content)) as archive:
                assert archive.testzip() is None
                csv_rows = list(csv.DictReader(StringIO(archive.read("dataset.csv").decode("utf-8"))))
                assert len(csv_rows) == 3
                for r in csv_rows:
                    assert r["original_name"].startswith("'=")
                eq_row = next(r for r in csv_rows if "tehlikeli" in r["text"])
                assert eq_row["text"].startswith("'=")
                plus_row = next(r for r in csv_rows if "ikinci" in r["text"])
                assert plus_row["text"].startswith("'+")
                neg_row = next(r for r in csv_rows if r["status"] == "negative")
                assert neg_row["class_name"] == "" and neg_row["split"] == "test"

            # Export Versioned Labelvion JSON & verify untouched canonical text + schema metadata.
            json_res = await client.post(f"{path1}/exports", headers=WRITE, json={"format": "openlabel_json", "token": preview1["token"]})
            assert json_res.status_code == 200, json_res.text
            with ZipFile(BytesIO(json_res.content)) as archive:
                assert archive.testzip() is None
                doc = json.loads(archive.read("openlabel.json").decode("utf-8"))
                assert doc["schema_version"] == "1.0"
                assert doc["format"] == "openlabel.text.v1"
                assert doc["offset_unit"] == "unicode_code_point" and doc["line_endings"] == "lf"
                assert doc["project"]["template"] == "sentiment_analysis"
                assert len(doc["items"]) == 3
                # Raw JSON keeps authentic text (CSV quoting applies only to CSV).
                assert any(item["text"].startswith("=SUM") for item in doc["items"])

            # 2. Span annotation project export (CSV texts.csv + spans.csv & Labelvion JSON)
            p2 = (await client.post(
                PROJECTS, headers=WRITE, json={"name": "NER Dışa Aktarma", "task_type": "span_annotation"},
            )).json()["id"]
            path2 = f"{PROJECTS}/{p2}"
            loc = (await client.post(f"{path2}/labels", headers=WRITE, json={"name": "LOC"})).json()["id"]
            org = (await client.post(f"{path2}/labels", headers=WRITE, json={"name": "ORG"})).json()["id"]

            doc1 = "İstanbul 🌱\r\nOpenLabel ekibi".encode("utf-8")
            doc2 = "Ankara güzel şehir.".encode("utf-8")
            assert (await client.post(f"{path2}/texts", headers=WRITE, files=[
                text_file("d1.txt", doc1), text_file("d2.txt", doc2),
            ])).status_code == 200
            items2 = {i["original_name"]: i["id"] for i in (await client.get(f"{path2}/texts")).json()["items"]}
            d1_detail = (await client.get(f"{path2}/texts/{items2['d1.txt']}")).json()
            c1 = d1_detail["content"]
            org_s = c1.index("OpenLabel")

            assert (await client.put(f"{path2}/texts/{items2['d1.txt']}/annotation-set", headers=WRITE, json={
                "classification_label_id": None,
                "spans": [
                    {"id": "s1", "label_id": loc, "start": 0, "end": 8},
                    {"id": "s2", "label_id": org, "start": org_s, "end": org_s + 9},
                ],
                "status": "labeled", "split": "train", "base_revision": 0,
            })).status_code == 200
            assert (await client.put(f"{path2}/texts/{items2['d2.txt']}/annotation-set", headers=WRITE, json={
                "classification_label_id": None,
                "spans": [{"id": "s3", "label_id": loc, "start": 0, "end": 6}],
                "status": "labeled", "split": "val", "base_revision": 0,
            })).status_code == 200

            preview2 = (await client.get(f"{path2}/exports/preview")).json()
            assert preview2["ready"] is True and preview2["spans"] == 3

            span_csv = await client.post(f"{path2}/exports", headers=WRITE, json={"format": "csv_text", "token": preview2["token"]})
            assert span_csv.status_code == 200
            with ZipFile(BytesIO(span_csv.content)) as archive:
                assert archive.testzip() is None
                texts_rows = list(csv.DictReader(StringIO(archive.read("texts.csv").decode("utf-8"))))
                spans_rows = list(csv.DictReader(StringIO(archive.read("spans.csv").decode("utf-8"))))
                assert len(texts_rows) == 2 and len(spans_rows) == 3
                assert {r["span_text"] for r in spans_rows} == {"İstanbul", "OpenLabel", "Ankara"}

            span_json = await client.post(f"{path2}/exports", headers=WRITE, json={"format": "openlabel_json", "token": preview2["token"]})
            assert span_json.status_code == 200
            with ZipFile(BytesIO(span_json.content)) as archive:
                assert archive.testzip() is None
                doc = json.loads(archive.read("openlabel.json").decode("utf-8"))
                d1_item = next(item for item in doc["items"] if item["original_name"] == "d1.txt")
                for span in d1_item["spans"]:
                    assert d1_item["text"][span["start"]:span["end"]] == span["text"]
                assert [s["text"] for s in d1_item["spans"]] == ["İstanbul", "OpenLabel"]

            # Stale preview returns 409 after edit.
            assert (await client.put(f"{path2}/texts/{items2['d2.txt']}/annotation-set", headers=WRITE, json={
                "classification_label_id": None, "spans": [], "status": "negative", "split": "val", "base_revision": 1,
            })).status_code == 200
            stale = await client.post(f"{path2}/exports", headers=WRITE, json={"format": "openlabel_json", "token": preview2["token"]})
            assert (stale.status_code, stale.json()) == (409, {"code": "export_preview_changed"})
            assert list((tmp_path / "tmp").iterdir()) == []

    asyncio.run(run())

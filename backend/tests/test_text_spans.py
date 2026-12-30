import asyncio

from test_stage2 import PROJECTS, WRITE, client_for
from test_text_import import text_file


def test_span_annotation_unicode_code_points_validation_and_quality(tmp_path):
    async def run():
        async with client_for(tmp_path) as client:
            proj = (await client.post(
                PROJECTS, headers=WRITE, json={"name": "NER Türkçe", "task_type": "span_annotation"},
            )).json()["id"]
            path = f"{PROJECTS}/{proj}"
            loc = (await client.post(f"{path}/labels", headers=WRITE, json={"name": "LOC"})).json()["id"]
            org = (await client.post(f"{path}/labels", headers=WRITE, json={"name": "ORG"})).json()["id"]

            # Mix Turkish chars, astral emoji, combining mark (e + U+0301), ZWJ emoji, and CRLF line endings.
            raw = "İstanbul 🌱\r\ncafe\u0301 👨‍👩‍👧‍👦 OpenLabel ekibi".encode("utf-8")
            up = await client.post(f"{path}/texts", headers=WRITE, files=[text_file("ner.txt", raw)])
            assert up.status_code == 200 and up.json()["total_imported"] == 1
            text_id = (await client.get(f"{path}/texts")).json()["items"][0]["id"]
            detail = (await client.get(f"{path}/texts/{text_id}")).json()
            content = detail["content"]
            assert "\r" not in content
            assert detail["char_count"] == len(content)

            ist_start, ist_end = 0, len("İstanbul")
            org_start = content.index("OpenLabel")
            org_end = org_start + len("OpenLabel")
            assert content[ist_start:ist_end] == "İstanbul"
            assert content[org_start:org_end] == "OpenLabel"

            # Save two spans (LOC + ORG) and verify persistence & exact code-point slices.
            saved = await client.put(f"{path}/texts/{text_id}/annotation-set", headers=WRITE, json={
                "classification_label_id": None,
                "spans": [
                    {"id": "sp1", "label_id": loc, "start": ist_start, "end": ist_end},
                    {"id": "sp2", "label_id": org, "start": org_start, "end": org_end},
                ],
                "status": "labeled",
                "split": "train",
                "base_revision": 0,
            })
            assert saved.status_code == 200, saved.text
            assert saved.json()["revision"] == 1 and len(saved.json()["spans"]) == 2

            # Reject out-of-bounds span (end > char_count).
            oob = await client.put(f"{path}/texts/{text_id}/annotation-set", headers=WRITE, json={
                "classification_label_id": None,
                "spans": [{"id": "sp-oob", "label_id": loc, "start": 0, "end": len(content) + 1}],
                "status": "labeled",
                "split": "train",
                "base_revision": 1,
            })
            assert (oob.status_code, oob.json()) == (422, {"code": "span_out_of_bounds"})

            # Reject duplicate identical span for same class.
            dup = await client.put(f"{path}/texts/{text_id}/annotation-set", headers=WRITE, json={
                "classification_label_id": None,
                "spans": [
                    {"id": "sp-a", "label_id": loc, "start": 0, "end": 4},
                    {"id": "sp-b", "label_id": loc, "start": 0, "end": 4},
                ],
                "status": "labeled",
                "split": "train",
                "base_revision": 1,
            })
            assert dup.status_code == 422

            # Edit span to introduce whitespace-only span + overlapping cross-class span -> quality warnings!
            space_idx = content.index(" ")
            warn_save = await client.put(f"{path}/texts/{text_id}/annotation-set", headers=WRITE, json={
                "classification_label_id": None,
                "spans": [
                    {"id": "sp1", "label_id": loc, "start": ist_start, "end": ist_end},
                    {"id": "sp-ov", "label_id": org, "start": ist_start + 2, "end": ist_end},
                    {"id": "sp-ws", "label_id": org, "start": space_idx, "end": space_idx + 1},
                ],
                "status": "labeled",
                "split": "train",
                "base_revision": 1,
            })
            assert warn_save.status_code == 200
            report = (await client.get(f"{path}/quality")).json()
            codes = {f["code"] for f in report["findings"]}
            assert {"whitespace_span", "overlapping_different_spans"} <= codes

            # Label in use by span cannot be deleted.
            assert (await client.delete(f"{path}/labels/{loc}", headers=WRITE)).status_code == 409

            # Statistics count total spans accurately.
            stats = (await client.get(f"{path}/statistics")).json()
            assert stats["task_type"] == "span_annotation" and stats["total_spans"] == 3

    asyncio.run(run())

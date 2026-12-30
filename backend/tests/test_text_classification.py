import asyncio

from test_stage2 import PROJECTS, WRITE, client_for
from test_text_import import text_file


def test_text_classification_workflow_revisions_navigation_splits_and_quality(tmp_path):
    async def run():
        async with client_for(tmp_path) as client:
            proj = (await client.post(
                PROJECTS, headers=WRITE, json={"name": "Haber Sınıflandırma", "task_type": "text_classification"},
            )).json()["id"]
            path = f"{PROJECTS}/{proj}"
            tech = (await client.post(f"{path}/labels", headers=WRITE, json={"name": "Teknoloji"})).json()["id"]
            sport = (await client.post(f"{path}/labels", headers=WRITE, json={"name": "Spor"})).json()["id"]

            lines = "\n".join([
                "Yapay zeka tabanlı yeni işlemci tanıtıldı.",
                "Maçın son dakikasında harika bir gol atıldı!",
                "Yazılım geliştiriciler yeni açık kaynak aracını duyurdu.",
                "Alakasız boş reklam içeriği.",
                "Henüz incelenmemiş bekleyen haber metni.",
            ]).encode("utf-8")
            up = await client.post(f"{path}/texts", headers=WRITE, data={"txt_mode": "lines"}, files=[text_file("haberler.txt", lines)])
            assert up.status_code == 200 and up.json()["total_imported"] == 5

            items = (await client.get(f"{path}/texts")).json()["items"]
            ids = [item["id"] for item in items]

            # Save classifications & check revision bump + 409 conflict.
            s0 = await client.put(f"{path}/texts/{ids[0]}/annotation-set", headers=WRITE, json={
                "classification_label_id": tech, "spans": [], "status": "labeled", "split": "unassigned", "base_revision": 0,
            })
            assert s0.status_code == 200 and s0.json()["revision"] == 1 and s0.json()["classification_label_id"] == tech
            stale = await client.put(f"{path}/texts/{ids[0]}/annotation-set", headers=WRITE, json={
                "classification_label_id": sport, "spans": [], "status": "labeled", "split": "unassigned", "base_revision": 0,
            })
            assert (stale.status_code, stale.json()) == (409, {"code": "revision_conflict"})

            assert (await client.put(f"{path}/texts/{ids[1]}/annotation-set", headers=WRITE, json={
                "classification_label_id": sport, "spans": [], "status": "labeled", "split": "unassigned", "base_revision": 0,
            })).status_code == 200
            assert (await client.put(f"{path}/texts/{ids[2]}/annotation-set", headers=WRITE, json={
                "classification_label_id": tech, "spans": [], "status": "labeled", "split": "unassigned", "base_revision": 0,
            })).status_code == 200
            assert (await client.put(f"{path}/texts/{ids[3]}/annotation-set", headers=WRITE, json={
                "classification_label_id": None, "spans": [], "status": "negative", "split": "unassigned", "base_revision": 0,
            })).status_code == 200

            # Label in use cannot be deleted.
            assert (await client.delete(f"{path}/labels/{tech}", headers=WRITE)).status_code == 409

            # Filter by label_id & navigation outside_filter check.
            tech_list = (await client.get(f"{path}/texts?label_id={tech}")).json()
            assert {item["id"] for item in tech_list["items"]} == {ids[0], ids[2]}
            nav_in = (await client.get(f"{path}/texts/{ids[0]}/navigation?label_id={tech}")).json()
            assert nav_in["outside_filter"] is False and nav_in["total"] == 2
            nav_out = (await client.get(f"{path}/texts/{ids[1]}/navigation?label_id={tech}")).json()
            assert nav_out["outside_filter"] is True and nav_out["total"] == 3

            # Deterministic dataset split on text_items.
            plan = (await client.post(f"{path}/splits", headers=WRITE, json={"train": 75, "val": 25, "test": 0, "seed": 42})).json()
            assert plan["eligible"] == 4 and plan["excluded"] == 1 and plan["counts"] == {"train": 3, "val": 1, "test": 0}
            assert (await client.post(f"{path}/splits", headers=WRITE, json={
                "action": "apply", "train": 75, "val": 25, "test": 0, "seed": 42, "token": plan["token"],
            })).status_code == 200

            # Statistics & project progress.
            stats = (await client.get(f"{path}/statistics")).json()
            assert stats["total_items"] == 5 and stats["labeled"] == 3 and stats["negative"] == 1 and stats["pending"] == 1
            assert stats["total_classifications"] == 3 and stats["completion"] == 80
            assert {c["name"]: c["images"] for c in stats["classes"]} == {"Teknoloji": 2, "Spor": 1}
            proj_meta = (await client.get(path)).json()
            assert proj_meta["image_count"] == 5 and proj_meta["completed_count"] == 4

            # Quality check is ready after valid split.
            quality = (await client.get(f"{path}/quality")).json()
            assert quality["ready"] is True

    asyncio.run(run())

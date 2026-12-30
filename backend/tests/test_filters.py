import asyncio

from test_annotations import box, payload
from test_quality_advanced import pattern_image
from test_stage2 import PROJECTS, WRITE, client_for, file, project


def test_filter_assets_and_navigation_by_class_for_detection_and_classification(tmp_path):
    async def run():
        async with client_for(tmp_path) as client:
            # 1. Object detection project
            det = await project(client, "Filtre Tespit")
            cat = (await client.post(f"{det}/labels", headers=WRITE, json={"name": "Kedi"})).json()["id"]
            dog = (await client.post(f"{det}/labels", headers=WRITE, json={"name": "Köpek"})).json()["id"]
            up = await client.post(f"{det}/assets", headers=WRITE, files=[
                file("a.png", pattern_image("circle")),
                file("b.png", pattern_image("diagonal")),
                file("c.png", pattern_image("checker")),
            ])
            ids = [row["asset_id"] for row in up.json()]
            assert (await client.put(f"{det}/assets/{ids[0]}/annotation-set", headers=WRITE,
                                     json=payload(cat, annotations=[box(cat, id="b1", x=5, y=5, width=20, height=20)],
                                                  status="labeled", split="train"))).status_code == 200
            assert (await client.put(f"{det}/assets/{ids[1]}/annotation-set", headers=WRITE,
                                     json=payload(dog, annotations=[box(dog, id="b2", x=5, y=5, width=20, height=20)],
                                                  status="labeled", split="train"))).status_code == 200
            assert (await client.put(f"{det}/assets/{ids[2]}/annotation-set", headers=WRITE,
                                     json=payload(cat, annotations=[
                                         box(cat, id="b3", x=5, y=5, width=20, height=20),
                                         box(dog, id="b4", x=40, y=40, width=20, height=20),
                                     ], status="labeled", split="val"))).status_code == 200

            cat_assets = (await client.get(f"{det}/assets?label_id={cat}")).json()
            assert {item["id"] for item in cat_assets["items"]} == {ids[0], ids[2]}
            dog_val = (await client.get(f"{det}/assets?label_id={dog}&split=val")).json()
            assert [item["id"] for item in dog_val["items"]] == [ids[2]]

            # Navigation with label_id marks non-matching anchor as outside_filter=True.
            nav_inside = (await client.get(f"{det}/assets/{ids[0]}/navigation?label_id={cat}")).json()
            assert nav_inside["outside_filter"] is False and nav_inside["total"] == 2
            nav_outside = (await client.get(f"{det}/assets/{ids[1]}/navigation?label_id={cat}")).json()
            assert nav_outside["outside_filter"] is True and nav_outside["total"] == 3

            # 2. Image classification project
            cls_proj = (await client.post(PROJECTS, headers=WRITE, json={"name": "Filtre Sınıf", "task_type": "image_classification"})).json()["id"]
            cls_path = f"{PROJECTS}/{cls_proj}"
            c1 = (await client.post(f"{cls_path}/labels", headers=WRITE, json={"name": "Güneşli"})).json()["id"]
            c2 = (await client.post(f"{cls_path}/labels", headers=WRITE, json={"name": "Bulutlu"})).json()["id"]
            up2 = await client.post(f"{cls_path}/assets", headers=WRITE, files=[
                file("s1.png", pattern_image("bars")),
                file("s2.png", pattern_image("triangle")),
            ])
            cids = [row["asset_id"] for row in up2.json()]
            assert (await client.put(f"{cls_path}/assets/{cids[0]}/annotation-set", headers=WRITE,
                                     json={"annotations": [], "classification_label_id": c1, "status": "labeled", "split": "train", "base_revision": 0})).status_code == 200
            assert (await client.put(f"{cls_path}/assets/{cids[1]}/annotation-set", headers=WRITE,
                                     json={"annotations": [], "classification_label_id": c2, "status": "labeled", "split": "val", "base_revision": 0})).status_code == 200

            filtered_cls = (await client.get(f"{cls_path}/assets?label_id={c1}")).json()
            assert [item["id"] for item in filtered_cls["items"]] == [cids[0]]

    asyncio.run(run())

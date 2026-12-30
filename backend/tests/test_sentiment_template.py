import asyncio

from test_stage2 import PROJECTS, WRITE, client_for
from test_text_import import text_file


def test_sentiment_analysis_template_defaults_customization_and_quality(tmp_path):
    async def run():
        async with client_for(tmp_path) as client:
            # Template mismatch rejected cleanly.
            bad = await client.post(
                PROJECTS, headers=WRITE,
                json={"name": "Hatalı Şablon", "task_type": "span_annotation", "template": "sentiment_analysis"},
            )
            assert bad.status_code == 422

            created = await client.post(
                PROJECTS, headers=WRITE,
                json={"name": "Müşteri Yorumları", "task_type": "text_classification", "template": "sentiment_analysis"},
            )
            assert created.status_code == 201, created.text
            proj = created.json()
            assert proj["task_type"] == "text_classification" and proj["template"] == "sentiment_analysis"
            path = f"{PROJECTS}/{proj['id']}"

            # Default classes Positive, Negative, Neutral seeded in exact sort order.
            labels = (await client.get(f"{path}/labels")).json()
            assert [l["name"] for l in labels] == ["Positive", "Negative", "Neutral"]
            pos_id, neg_id, neu_id = [l["id"] for l in labels]

            # User can customize classes: add a new class and rename an existing one.
            custom = await client.post(f"{path}/labels", headers=WRITE, json={"name": "Mixed"})
            assert custom.status_code == 201
            renamed = await client.patch(f"{path}/labels/{custom.json()['id']}", headers=WRITE, json={"name": "Karışık"})
            assert renamed.status_code == 200 and renamed.json()["name"] == "Karışık"
            assert (await client.delete(f"{path}/labels/{custom.json()['id']}", headers=WRITE)).status_code == 204

            # Import texts including near-duplicate pair across splits + severe class imbalance (5 Positive vs 1 Negative, Neutral unused).
            reviews = "\n".join([
                "Ürün beklediğimden çok daha kaliteli çıktı, çok memnunum!",
                "Ürün beklediğimden çok daha kaliteli çıktı, çok memnunum.",  # near-duplicate of first
                "Harika kargo hızı ve özenli paketleme.",
                "Müşteri hizmetleri çok ilgili ve çözüm odaklıydı.",
                "Fiyatına göre performansı muhteşem.",
                "Tam zamanında teslim edildi, çok beğendim.",
                "Kargo hasarlı geldi, hiç memnun kalmadım.",
            ]).encode("utf-8")
            up = await client.post(f"{path}/texts", headers=WRITE, data={"txt_mode": "lines"}, files=[text_file("yorumlar.txt", reviews)])
            assert up.status_code == 200 and up.json()["total_imported"] == 7

            items = (await client.get(f"{path}/texts")).json()["items"]
            by_preview = {item["preview"]: item["id"] for item in items}
            id_a = next(i for p, i in by_preview.items() if p.endswith("memnunum!"))
            id_b = next(i for p, i in by_preview.items() if p.endswith("memnunum."))
            id_neg = next(i for p, i in by_preview.items() if "hasarlı" in p)
            others = [item["id"] for item in items if item["id"] not in {id_a, id_b, id_neg}]

            # Put near-duplicate pair in different splits with conflicting labels -> cross_split_leakage + inconsistent_similar_labels.
            assert (await client.put(f"{path}/texts/{id_a}/annotation-set", headers=WRITE, json={
                "classification_label_id": pos_id, "spans": [], "status": "labeled", "split": "train", "base_revision": 0,
            })).status_code == 200
            assert (await client.put(f"{path}/texts/{id_b}/annotation-set", headers=WRITE, json={
                "classification_label_id": neg_id, "spans": [], "status": "labeled", "split": "val", "base_revision": 0,
            })).status_code == 200
            for tid in others:
                assert (await client.put(f"{path}/texts/{tid}/annotation-set", headers=WRITE, json={
                    "classification_label_id": pos_id, "spans": [], "status": "labeled", "split": "train", "base_revision": 0,
                })).status_code == 200
            assert (await client.put(f"{path}/texts/{id_neg}/annotation-set", headers=WRITE, json={
                "classification_label_id": neg_id, "spans": [], "status": "labeled", "split": "train", "base_revision": 0,
            })).status_code == 200

            stats = (await client.get(f"{path}/statistics")).json()
            assert stats["template"] == "sentiment_analysis" and stats["completion"] == 100
            assert {c["name"]: c["images"] for c in stats["classes"]} == {"Positive": 5, "Negative": 2, "Neutral": 0}

            report = (await client.get(f"{path}/quality")).json()
            assert report["ready"] is True
            codes = {f["code"] for f in report["findings"]}
            assert {"similar_texts", "cross_split_leakage", "inconsistent_similar_labels", "unused_class"} <= codes
            assert report["summary"]["similar_pairs"] == 1 and report["summary"]["cross_split_leaks"] == 1

    asyncio.run(run())

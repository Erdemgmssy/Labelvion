import asyncio

from test_stage2 import PROJECTS, WRITE, client_for


def text_file(name: str, data: bytes, mime: str = "text/plain"):
    return "files", (name, data, mime)


def test_text_import_txt_csv_unicode_line_endings_and_error_isolation(tmp_path):
    async def run():
        async with client_for(tmp_path) as client:
            proj = (await client.post(
                PROJECTS, headers=WRITE, json={"name": "Metin İçe Aktarma", "task_type": "text_classification"},
            )).json()["id"]
            base = f"{PROJECTS}/{proj}/texts"

            # 1. Mixed upload: UTF-8 TXT (CRLF + Turkish + emoji), UTF-8 BOM CSV (multiline cell),
            # corrupt non-UTF-8 bytes, NUL binary file, unsupported extension.
            txt_doc = "Merhaba dünya! 🌱\r\nİkinci satır: ğüşıöçĞÜŞİÖÇ\rÜçüncü satır 👨‍👩‍👧‍👦".encode("utf-8")
            csv_doc = "\ufeffid,metin,not\r\n1,\"Çok güzel bir ürün 😊\r\nTavsiye ederim!\",ok\r\n2,   ,empty\r\n3,Harika hizmet!,ok\r\n".encode("utf-8")
            bad_utf8 = b"\xff\xfe\x00invalid"
            bad_nul = b"hello\x00world"
            unsupported = b'{"a": 1}'

            # Preview first — must NOT insert anything into DB.
            preview = await client.post(
                f"{base}/preview",
                headers=WRITE,
                data={"txt_mode": "document"},
                files=[
                    text_file("belge.txt", txt_doc),
                    text_file("yorumlar.csv", csv_doc, "text/csv"),
                    text_file("bozuk.txt", bad_utf8),
                    text_file("ikili.txt", bad_nul),
                    text_file("yanlis.json", unsupported, "application/json"),
                ],
            )
            assert preview.status_code == 200, preview.text
            p = preview.json()
            assert p["total_valid"] == 3 and p["total_duplicates"] == 0 and p["total_empty"] == 1
            by_name = {f["name"]: f for f in p["files"]}
            assert by_name["belge.txt"]["valid"] == 1 and by_name["belge.txt"]["error"] is None
            assert by_name["yorumlar.csv"]["valid"] == 2 and by_name["yorumlar.csv"]["selected_column"] == "metin"
            assert by_name["yorumlar.csv"]["columns"] == ["id", "metin", "not"]
            assert by_name["bozuk.txt"]["error"] == "invalid_utf8"
            assert by_name["ikili.txt"]["error"] == "invalid_utf8"
            assert by_name["yanlis.json"]["error"] == "unsupported_text_file"
            assert (await client.get(base)).json()["total"] == 0

            # Actual import — valid files succeed, invalid files report per-file errors cleanly.
            imported = await client.post(
                base,
                headers=WRITE,
                data={"txt_mode": "document"},
                files=[
                    text_file("belge.txt", txt_doc),
                    text_file("yorumlar.csv", csv_doc, "text/csv"),
                    text_file("bozuk.txt", bad_utf8),
                ],
            )
            assert imported.status_code == 200, imported.text
            res = imported.json()
            assert res["total_imported"] == 3 and res["total_duplicates"] == 0 and res["total_empty"] == 1

            listed = (await client.get(base)).json()
            assert listed["total"] == 3
            # Verify line endings normalized to \n and Unicode intact!
            doc_item = next(item for item in listed["items"] if item["original_name"] == "belge.txt")
            detail = (await client.get(f"{base}/{doc_item['id']}")).json()
            assert "\r" not in detail["content"]
            assert detail["content"] == "Merhaba dünya! 🌱\nİkinci satır: ğüşıöçĞÜŞİÖÇ\nÜçüncü satır 👨‍👩‍👧‍👦"
            assert detail["char_count"] == len(detail["content"])

            # Re-uploading identical content detects duplicates cleanly without adding rows.
            dup = await client.post(
                base,
                headers=WRITE,
                data={"txt_mode": "document"},
                files=[text_file("belge_kopya.txt", txt_doc)],
            )
            assert dup.status_code == 200
            assert dup.json()["total_imported"] == 0 and dup.json()["total_duplicates"] == 1
            assert (await client.get(base)).json()["total"] == 3

            # Line-by-line TXT mode imports each non-empty line and deduplicates within batch.
            lines_data = "Satır bir\r\n\r\nSatır iki 🚀\nSatır bir\n".encode("utf-8")
            lines_res = await client.post(
                base,
                headers=WRITE,
                data={"txt_mode": "lines"},
                files=[text_file("satirlar.txt", lines_data)],
            )
            assert lines_res.status_code == 200
            assert lines_res.json()["total_imported"] == 2 and lines_res.json()["total_duplicates"] == 1
            assert lines_res.json()["total_empty"] == 2

            # Explicit invalid CSV column returns file-level invalid_csv error.
            bad_col = await client.post(
                f"{base}/preview",
                headers=WRITE,
                data={"csv_column": "olmayan_sutun"},
                files=[text_file("yorumlar.csv", csv_doc, "text/csv")],
            )
            assert bad_col.status_code == 200
            assert bad_col.json()["files"][0]["error"] == "invalid_csv"

    asyncio.run(run())

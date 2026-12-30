import asyncio
from io import BytesIO
import json
from zipfile import ZipFile

import pytest

from openlabel.exporters import detection
from openlabel.storage import database
from openlabel.storage.datasets import load_dataset, review_dataset
from openlabel.storage.splits import target_counts
from test_annotations import box, payload, setup
from test_stage2 import WRITE, client_for, file, image_bytes, project


async def exported_fixture(client):
    path = await project(client, "Örnek görüntüler")
    class_ids = []
    for name in ('Çiçek: "mor" 🌱', "Işık"):
        response = await client.post(f"{path}/labels", headers=WRITE, json={"name": name})
        class_ids.append(response.json()["id"])
    uploaded = await client.post(f"{path}/assets", headers=WRITE, files=[
        file(f"görüntü {index}.png", image_bytes(color=index * 20)) for index in range(5)
    ])
    ids = [item["asset_id"] for item in uploaded.json()]
    assert all(ids)
    specs = [('labeled', 'train'), ('negative', 'val'), ('negative', 'test'), ('pending', 'train'), ('labeled', 'unassigned')]
    for index, (state, split) in enumerate(specs):
        annotations = [] if state != 'labeled' else [box(class_ids[0], id=f'fixture-{index}', x=2.25, y=3.5, width=7.75, height=8)]
        if index == 0:
            annotations.append(box(class_ids[1], id='second-class', x=12, y=0, width=3, height=6))
        saved = await client.put(f"{path}/assets/{ids[index]}/annotation-set", headers=WRITE,
                                 json=payload(class_ids[0], annotations=annotations, status=state, split=split))
        assert saved.status_code == 200, saved.text
    return path, ids, class_ids


def test_statistics_yolo_and_coco_round_trip_and_optional_split(tmp_path):
    async def run():
        async with client_for(tmp_path) as client:
            path, ids, classes = await exported_fixture(client)
            stats = (await client.get(f"{path}/statistics")).json()
            assert {key: stats[key] for key in ('total_images', 'labeled', 'negative', 'pending', 'total_boxes', 'class_count', 'completion')} == {
                'total_images': 5, 'labeled': 2, 'negative': 2, 'pending': 1, 'total_boxes': 3, 'class_count': 2, 'completion': 80,
            }
            assert stats['splits'] == {'train': 2, 'val': 1, 'test': 1, 'unassigned': 1}
            assert [(row['id'], row['objects'], row['images']) for row in stats['classes']] == [(classes[0], 2, 2), (classes[1], 1, 1)]
            preview = (await client.get(f"{path}/exports/preview")).json()
            assert preview['ready'] and preview['images'] == 3 and preview['negative'] == 2 and preview['boxes'] == 2
            assert {row['id']: row['reasons'] for row in preview['excluded']} == {ids[3]: ['pending_image'], ids[4]: ['unassigned_image']}
            archives = {}
            for kind in ('yolo', 'coco'):
                request = {'format': kind, 'token': preview['token']}
                response = await client.post(f"{path}/exports", headers=WRITE, json=request)
                assert response.status_code == 200, response.text
                assert response.headers['content-type'] == 'application/zip'
                assert response.headers['content-disposition'] == f'attachment; filename="openlabel-{kind}.zip"'
                repeated = await client.post(f"{path}/exports", headers=WRITE, json=request)
                assert repeated.content == response.content
                archives[kind] = response.content
                with ZipFile(BytesIO(response.content)) as archive:
                    assert archive.testzip() is None
                    for split, image_id in zip(('train', 'val', 'test'), ids):
                        actual = archive.read(f'images/{split}/{image_id}.png')
                        assert actual == (tmp_path / 'media' / f'{image_id}.png').read_bytes()
                    assert not any(ids[3] in name or ids[4] in name for name in archive.namelist())
            with ZipFile(BytesIO(archives['yolo'])) as archive:
                yaml = archive.read('data.yaml').decode('utf-8')
                assert f'test: images/test' in yaml
                assert json.loads(next(line[7:] for line in yaml.splitlines() if line.startswith('names: '))) == ['Çiçek: "mor" 🌱', 'Işık']
                rows = [line.split() for line in archive.read(f'labels/train/{ids[0]}.txt').decode().splitlines()]
                class_zero = next(row for row in rows if row[0] == '0')
                center_x, center_y, width, height = map(float, class_zero[1:])
                assert ((center_x - width / 2) * 30, (center_y - height / 2) * 18, width * 30, height * 18) == pytest.approx((2.25, 3.5, 7.75, 8))
                assert {row[0] for row in rows} == {'0', '1'}
                assert archive.read(f'labels/val/{ids[1]}.txt') == archive.read(f'labels/test/{ids[2]}.txt') == b''
            with ZipFile(BytesIO(archives['coco'])) as archive:
                train = json.loads(archive.read('annotations/instances_train.json'))
                validation = json.loads(archive.read('annotations/instances_val.json'))
                test = json.loads(archive.read('annotations/instances_test.json'))
                assert train['categories'] == [{'id': 1, 'name': 'Çiçek: "mor" 🌱'}, {'id': 2, 'name': 'Işık'}]
                annotation = next(row for row in train['annotations'] if row['category_id'] == 1)
                assert annotation['bbox'] == [2.25, 3.5, 7.75, 8]
                assert annotation['area'] == 62 and annotation['iscrowd'] == 0
                assert len({group['images'][0]['id'] for group in [train, validation, test]}) == 3
                assert validation['annotations'] == test['annotations'] == []

            saved = await client.put(f"{path}/assets/{ids[2]}/annotation-set", headers=WRITE,
                                     json={'annotations': [], 'base_revision': 1, 'status': 'negative', 'split': 'unassigned'})
            assert saved.status_code == 200
            stale = await client.post(f"{path}/exports", headers=WRITE, json={'format': 'yolo', 'token': preview['token']})
            assert (stale.status_code, stale.json()) == (409, {'code': 'export_preview_changed'})
            fresh = (await client.get(f"{path}/exports/preview")).json()
            for kind in ('yolo', 'coco'):
                response = await client.post(f"{path}/exports", headers=WRITE, json={'format': kind, 'token': fresh['token']})
                with ZipFile(BytesIO(response.content)) as archive:
                    assert not any('/test/' in name or name.endswith('_test.json') for name in archive.namelist())
                    if kind == 'yolo':
                        assert b'test:' not in archive.read('data.yaml')
            assert list((tmp_path / 'tmp').iterdir()) == []

    asyncio.run(run())


@pytest.mark.parametrize('total,weights,expected', [(10, (7000, 2000, 1000), [7, 2, 1]),
    (3, (9800, 100, 100), [1, 1, 1]), (2, (8000, 2000, 0), [1, 1, 0]), (7, (8000, 2000, 0), [6, 1, 0])])
def test_split_rounding_and_small_sets(total, weights, expected):
    assert target_counts(total, weights) == expected


def test_split_preview_apply_and_annotation_revision(tmp_path):
    async def run():
        async with client_for(tmp_path) as client:
            path, label = await setup(client, tmp_path, 11)
            url = f'{path}/splits'
            with database.write_transaction(tmp_path / 'openlabel.sqlite3') as connection:
                connection.execute("UPDATE assets SET status = 'negative', split = 'val' WHERE id != 'asset10'")
            settings = {'train': 70, 'val': 20, 'test': 10, 'seed': 548}
            proposed = await client.post(url, headers=WRITE, json=settings)
            assert proposed.status_code == 200, proposed.text
            plan = proposed.json()
            assert plan['counts'] == {'train': 7, 'val': 2, 'test': 1}
            assert plan['eligible'] == 10 and plan['excluded'] == 1 and plan['reassigned'] == 8
            assert (await client.post(url, headers=WRITE, json=settings)).json() == plan
            assert (await client.post(url, headers=WRITE, json={**settings, 'seed': 7})).json()['changes'] != plan['changes']
            assert (await client.get(f'{path}/assets/asset0')).json()['split'] == 'val'
            invalid = await client.post(url, headers=WRITE, json={**settings, 'test': 9})
            assert invalid.json() == {'code': 'invalid_split_ratios'}
            assert (await client.post(url, headers=WRITE, json={**settings, 'action': 'apply'})).json() == {'code': 'split_preview_required'}
            assert (await client.post(url, headers=WRITE, json={**settings, 'train': 69.25, 'val': 20.75})).status_code == 200
            image_url = f"{path}/assets/{plan['changes'][0]['id']}"
            original = (await client.get(image_url)).json()
            updated = await client.put(f'{image_url}/annotation-set', headers=WRITE, json=payload(label, split='val'))
            assert updated.status_code == 200 and updated.json()['revision'] == original['revision'] + 1
            stale = await client.post(url, headers=WRITE, json={**settings, 'action': 'apply', 'token': plan['token']})
            assert (stale.status_code, stale.json()) == (409, {'code': 'split_preview_changed'})
            latest = (await client.post(url, headers=WRITE, json=settings)).json()
            concurrent = await asyncio.gather(*[client.post(url, headers=WRITE, json={**settings, 'action': 'apply', 'token': latest['token']}) for _ in range(2)])
            assert sorted(result.status_code for result in concurrent) == [200, 409]
            changed = (await client.get(image_url)).json()
            assert changed['revision'] == original['revision'] + 2
            rejected = await client.put(f'{image_url}/annotation-set', headers=WRITE, json=payload(label, base_revision=1))
            assert rejected.json() == {'code': 'revision_conflict'}
            assert (await client.post(url, headers=WRITE, json=settings)).json()['changes'] == []
            pending = (await client.get(f'{path}/assets/asset10')).json()
            assert pending['revision'] == 0 and pending['split'] == 'unassigned'
            with database.connect(tmp_path / 'openlabel.sqlite3') as connection:
                connection.execute("UPDATE assets SET status = 'pending'")
            assert (await client.post(url, headers=WRITE, json=settings)).json() == {'code': 'split_too_small'}
            assert (await client.post(url, headers=WRITE, json={**settings, 'action': 'apply', 'token': latest['token']})).json() == {'code': 'split_preview_changed'}

    asyncio.run(run())


def test_quality_detects_legacy_corruption_and_media_loss(tmp_path):
    async def run():
        async with client_for(tmp_path) as client:
            path, ids, classes = await exported_fixture(client)
            project_id = path.rsplit('/', 1)[-1]
            (tmp_path / 'media' / f'{ids[0]}.png').unlink()
            with database.connect(tmp_path / 'openlabel.sqlite3') as connection:
                connection.execute('PRAGMA foreign_keys = OFF')
                connection.execute('PRAGMA ignore_check_constraints = ON')
                connection.executemany('INSERT INTO annotations VALUES (?, ?, ?, ?, ?, ?, ?, ?)', [
                    ('duplicate', project_id, ids[0], classes[0], 2.25, 3.5, 7.75, 8),
                    ('outside', project_id, ids[0], classes[0], 30, 0, 4, 4),
                    ('nonpositive', project_id, ids[0], classes[0], 0, 0, 0, 4),
                    ('infinite', project_id, ids[0], classes[0], 0, 0, float('inf'), 4),
                    ('wrongclass', project_id, ids[1], 'absent-label', 0, 0, 4, 4),
                    ('noimage', project_id, 'absent-image', classes[0], 0, 0, 4, 4),
                ])
                connection.execute("UPDATE assets SET status='labeled' WHERE id=?", (ids[2],))
            report = (await client.get(f'{path}/quality')).json()
            codes = {finding['code'] for finding in report['findings']}
            assert codes >= {'missing_media', 'duplicate_boxes', 'box_outside_image', 'nonpositive_box', 'invalid_coordinates',
                             'invalid_label_reference', 'orphan_boxes', 'negative_with_boxes', 'labeled_without_boxes',
                             'train_without_objects', 'pending_image', 'unassigned_image'}
            assert not report['ready']
            assert {row['severity'] for row in report['findings']} >= {'error', 'warning'}
            preview = (await client.get(f'{path}/exports/preview')).json()
            refused = await client.post(f'{path}/exports', headers=WRITE, json={'format': 'coco', 'token': preview['token']})
            assert (refused.status_code, refused.json()) == (409, {'code': 'export_blocked'})
            assert list((tmp_path / 'tmp').iterdir()) == []

    asyncio.run(run())


def test_zip_errors_and_interrupted_download_close_the_temp_file(tmp_path, monkeypatch):
    async def run():
        async with client_for(tmp_path) as client:
            path, _, _ = await exported_fixture(client)
            preview = (await client.get(f'{path}/exports/preview')).json()

            def fail(*_args, **_kwargs):
                raise OSError('synthetic write failure')

            with monkeypatch.context() as scoped:
                scoped.setattr(detection, 'copyfileobj', fail)
                response = await client.post(f'{path}/exports', headers=WRITE, json={'format': 'yolo', 'token': preview['token']})
                assert (response.status_code, response.json()) == (500, {'code': 'export_failed'})
            assert list((tmp_path / 'tmp').iterdir()) == []
            review = review_dataset(load_dataset(tmp_path / 'openlabel.sqlite3', path.rsplit('/', 1)[-1]), tmp_path)
            stream = detection.build_archive(tmp_path, review, 'yolo')
            sent = []

            async def send(message):
                sent.append(message['type'])
                if message['type'] == 'http.response.body':
                    raise OSError('synthetic disconnect')

            async def receive():
                return {'type': 'http.disconnect'}

            from starlette.requests import ClientDisconnect
            with pytest.raises(ClientDisconnect):
                await detection.ArchiveDownload(stream, 'yolo')({'type': 'http', 'asgi': {'spec_version': '2.4'}}, receive, send)
            assert sent == ['http.response.start', 'http.response.body'] and stream.closed
            assert list((tmp_path / 'tmp').iterdir()) == []

    asyncio.run(run())

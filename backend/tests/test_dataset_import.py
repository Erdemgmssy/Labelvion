import asyncio
from io import BytesIO
import json
from pathlib import Path
import stat
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import pytest

from labelvion.importers import archive as archive_module, detection
from test_datasets import exported_fixture
from test_stage2 import PROJECTS, WRITE, client_for, image_bytes, rotated_jpeg


IMPORTS = '/api/v1/dataset-imports'
PROJECT_NAME = 'Veri seti · Çiçek 🌱'


def make_zip(entries):
    stream = BytesIO()
    with ZipFile(stream, 'w', compression=ZIP_DEFLATED) as archive:
        for path, content in entries:
            archive.writestr(path, content)
    return stream.getvalue()


def yolo_entries(label='0 0.5 0.5 0.5 0.5', config=None):
    return [
        ('Örnek/data.yaml', config or 'train: [images/train]\nval: val.txt\nnames:\n  0: "Çiçek 🌱"\n'),
        ('Örnek/val.txt', './images/val/negatif alan.png\n'),
        ('Örnek/images/train/sentetik.png', image_bytes(color=20)),
        ('Örnek/images/val/negatif alan.png', image_bytes(color=30)),
        ('Örnek/labels/train/sentetik.txt', label),
    ]


def coco_entries(**overrides):
    data = {'images': [{'id': 1, 'file_name': 'sentetik.png', 'width': 30, 'height': 18}],
            'categories': [{'id': 42, 'name': 'Çiçek 🌱'}],
            'annotations': [{'id': 1, 'image_id': 1, 'category_id': 42, 'bbox': [0.5, 1.5, 8.25, 4]}], **overrides}
    return [('Veri/train/_annotations.coco.json', json.dumps(data)), ('Veri/train/sentetik.png', image_bytes())]


async def submit(client, file_format, contents, token=None, name=PROJECT_NAME, headers=WRITE):
    fields = {'name': name} if token is None else {'name': name, 'token': token}
    suffix = '/preview' if token is None else ''
    return await client.post(f'{IMPORTS}/{file_format}{suffix}', headers=headers, data=fields,
                             files={'archive': ('Veri Seti.zip', contents, 'application/zip')})


@pytest.mark.parametrize('file_format', ['yolo', 'coco'])
def test_import_existing_export_preserves_geometry_classes_and_splits(tmp_path, file_format):
    async def run():
        async with client_for(tmp_path) as client:
            source, ids, _ = await exported_fixture(client)
            info = (await client.get(f'{source}/exports/preview')).json()
            archive = await client.post(f'{source}/exports', headers=WRITE, json={'format': file_format, 'token': info['token']})
            assert archive.status_code == 200
            existing_files = set((tmp_path / 'media').iterdir())
            preview = await submit(client, file_format, archive.content)
            assert preview.status_code == 200, preview.text
            result = preview.json()
            assert result['labels'] == ['Çiçek: "mor" 🌱', 'Işık']
            assert (result['images'], result['boxes'], result['negative']) == (3, 2, 2)
            assert result['splits'] == {'train': 1, 'val': 1, 'test': 1}
            assert len((await client.get(PROJECTS)).json()) == 1
            assert set((tmp_path / 'media').iterdir()) == existing_files
            stale = await submit(client, file_format, archive.content, result['token'], name='Changed')
            assert (stale.status_code, stale.json()['code']) == (409, 'import_preview_changed')
            stale = await submit(client, file_format, b'different bytes', result['token'])
            assert (stale.status_code, stale.json()['code']) == (409, 'import_preview_changed')
            imported = await submit(client, file_format, archive.content, result['token'])
            assert imported.status_code == 201, imported.text
            assert imported.json()['name'] == PROJECT_NAME
            target = f'{PROJECTS}/{imported.json()["id"]}'
            labels = {label['id']: label['name'] for label in (await client.get(f'{target}/labels')).json()}
            assets = (await client.get(f'{target}/assets')).json()['items']
            for asset in assets:
                index = ['train', 'val', 'test'].index(asset['split'])
                assert Path(asset['original_name']).stem == ids[index] and asset['revision'] == 1
                assert asset['status'] == ('labeled' if index == 0 else 'negative')
                detail = (await client.get(f'{target}/assets/{asset["id"]}')).json()
                boxes = {labels[box['label_id']]: tuple(box[key] for key in ('x', 'y', 'width', 'height')) for box in detail['annotations']}
                if index == 0:
                    assert boxes[result['labels'][0]] == pytest.approx((2.25, 3.5, 7.75, 8))
                    assert boxes['Işık'] == pytest.approx((12, 0, 3, 6))
                else:
                    assert boxes == {}
                for suffix in ('', '?thumbnail=true'):
                    media = await client.get(f'{target}/assets/{asset["id"]}/media{suffix}')
                    assert media.content.startswith(b'\x89PNG')
            repeated = await submit(client, file_format, archive.content, result['token'])
            assert (repeated.status_code, repeated.json()['code']) == (409, 'import_already_applied')
            assert len((await client.get(PROJECTS)).json()) == 2
            assert len(list((tmp_path / 'media').iterdir())) == len(existing_files) + 3
            assert not list((tmp_path / 'tmp').iterdir())
    asyncio.run(run())


def test_common_yolo_layout_and_coco_folder_preview(tmp_path):
    async def run():
        async with client_for(tmp_path) as client:
            yolo = await submit(client, 'yolo', make_zip(yolo_entries()))
            assert yolo.status_code == 200, yolo.text
            assert yolo.json()['splits'] == {'train': 1, 'val': 1} and yolo.json()['negative'] == 1
            coco = await submit(client, 'coco', make_zip(coco_entries()))
            assert coco.status_code == 200, coco.text
            assert coco.json()['splits'] == {'train': 1} and coco.json()['labels'] == ['Çiçek 🌱']
    asyncio.run(run())


def test_coco_keeps_boxes_on_encoded_jpeg_raster(tmp_path):
    async def run():
        async with client_for(tmp_path) as client:
            entries = coco_entries(images=[{'id': 1, 'file_name': 'sentetik.jpg', 'width': 30, 'height': 18}])
            entries[1] = ('Veri/train/sentetik.jpg', rotated_jpeg())
            archive = make_zip(entries)
            preview = await submit(client, 'coco', archive)
            assert preview.status_code == 200, preview.text
            imported = await submit(client, 'coco', archive, preview.json()['token'])
            assert imported.status_code == 201, imported.text
            path = f'{PROJECTS}/{imported.json()["id"]}/assets'
            asset = (await client.get(path)).json()['items'][0]
            assert (asset['width'], asset['height']) == (30, 18)
            detail = (await client.get(f'{path}/{asset["id"]}')).json()
            assert [detail['annotations'][0][key] for key in ('x', 'y', 'width', 'height')] == [0.5, 1.5, 8.25, 4]
    asyncio.run(run())


@pytest.mark.parametrize(('variant', 'code'), [
    ('traversal', 'unsafe_import_path'), ('collision', 'unsafe_import_path'), ('link', 'invalid_import_zip'),
    ('corrupt', 'invalid_import_zip'), ('crc', 'invalid_import_zip'), ('class', 'invalid_import_annotations'),
    ('yaml_alias', 'invalid_import_annotations'),
    ('box', 'box_out_of_bounds'), ('missing', 'import_missing_file'), ('image', 'invalid_image'),
    ('dimensions', 'import_dimensions_changed'), ('duplicate', 'duplicate_image'), ('expanded', 'import_limit'),
])
def test_invalid_archive_does_not_write(tmp_path, monkeypatch, variant, code):
    entries = yolo_entries()
    file_format = 'yolo'
    if variant == 'traversal':
        entries.append(('../escape.txt', 'outside'))
    elif variant == 'collision':
        entries.append(('ÖRNEK/extra.txt', 'case collision'))
    elif variant == 'link':
        link = ZipInfo('link.png')
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        entries.append((link, 'target'))
    elif variant == 'class':
        entries = yolo_entries('2 0.5 0.5 0.4 0.4')
    elif variant == 'yaml_alias':
        entries = yolo_entries(config='train: &images images/train\nval: *images\nnames: [Object]\n')
    elif variant == 'box':
        entries = yolo_entries('0 0.1 0.5 0.5 0.5')
    elif variant == 'missing':
        entries[1] = (entries[1][0], './images/val/missing.png\n')
    elif variant == 'image':
        entries[2] = (entries[2][0], b'invalid PNG')
    elif variant == 'dimensions':
        file_format = 'coco'
        entries = coco_entries(images=[{'id': 1, 'file_name': 'sentetik.png', 'width': 1, 'height': 1}])
    elif variant == 'duplicate':
        entries[3] = (entries[3][0], entries[2][1])
    elif variant == 'expanded':
        monkeypatch.setattr(archive_module, 'MAX_EXPANDED_BYTES', 64)
    if variant == 'crc':
        entries[-1] = (ZipInfo(entries[-1][0]), '0 0.5 0.5 0.5 0.5')
    contents = b'not a zip' if variant == 'corrupt' else make_zip(entries)
    if variant == 'crc':
        contents = contents.replace(b'0 0.5 0.5 0.5 0.5', b'0 0.4 0.5 0.5 0.5')

    async def run():
        async with client_for(tmp_path) as client:
            rejected = await submit(client, file_format, contents)
            assert rejected.status_code in (409, 413, 422) and rejected.json()['code'] == code, rejected.text
            assert (await client.get(PROJECTS)).json() == []
            assert all(not list((tmp_path / folder).iterdir()) for folder in ('media', 'tmp', 'thumbnails'))
    asyncio.run(run())


def test_failed_transaction_rolls_back_new_project_and_managed_files(tmp_path, monkeypatch):
    original = detection.save_project

    def fail_after_insert(*args):
        original(*args)
        raise OSError('synthetic failure')

    monkeypatch.setattr(detection, 'save_project', fail_after_insert)

    async def run():
        async with client_for(tmp_path) as client:
            archive = make_zip(yolo_entries())
            assert (await submit(client, 'yolo', archive, headers={})).status_code == 403
            preview = await submit(client, 'yolo', archive)
            response = await submit(client, 'yolo', archive, preview.json()['token'])
            assert response.status_code == 500 and response.json()['code'] == 'import_save_failed'
            assert (await client.get(PROJECTS)).json() == []
            assert all(not list((tmp_path / folder).iterdir()) for folder in ('media', 'tmp', 'thumbnails'))
    asyncio.run(run())

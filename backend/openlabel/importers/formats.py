from dataclasses import dataclass, field
import json
from math import isfinite
from pathlib import PurePosixPath
import re

import yaml

from openlabel.api.annotations import AssetSplit, MAX_ANNOTATIONS
from openlabel.api.errors import ApiError
from openlabel.api.projects import valid_name
from openlabel.importers.archive import Members, safe_path
from openlabel.storage.media import SUFFIXES


SOURCE_TEXT_LIMIT = 256 * 1024
COCO_JSON_LIMIT = 8 * 1024 * 1024
MAX_LABELS = 1000
MAX_BOXES = 100_000
SPLITS: dict[str, AssetSplit] = {'train': 'train', 'val': 'val', 'valid': 'val', 'validation': 'val', 'test': 'test'}


@dataclass(frozen=True)
class ImportBox:
    label: str
    coordinates: tuple[float, float, float, float]


@dataclass
class ImportImage:
    path: str
    split: AssetSplit
    dimensions: tuple[int, int] | None = None
    boxes: list[ImportBox] = field(default_factory=list)

    def add_box(self, box: ImportBox) -> None:
        if len(self.boxes) >= MAX_ANNOTATIONS:
            raise ApiError(413, 'import_limit')
        self.boxes.append(box)


@dataclass
class ImportDataset:
    labels: list[str]
    images: list[ImportImage]


def invalid() -> ApiError:
    return ApiError(422, 'invalid_import_annotations')


def as_mapping(value: object) -> dict:
    if not isinstance(value, dict):
        raise invalid()
    return value


def as_list(value: object) -> list:
    if not isinstance(value, list):
        raise invalid()
    return value


def as_text(value: object) -> str:
    if not isinstance(value, str):
        raise invalid()
    return value


def as_id(value: object) -> int:
    if type(value) is not int or not 0 <= value <= 2**53 - 1:
        raise invalid()
    return value


def label_names(values: list) -> list[str]:
    if len(values) > MAX_LABELS:
        raise ApiError(413, 'import_limit')
    names = [valid_name(as_text(value)) for value in values]
    if len({name.casefold() for name in names}) != len(names):
        raise ApiError(422, 'duplicate_label')
    return names


def unique_mapping(pairs: list[tuple]) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise invalid()
    return result


class DatasetYamlLoader(yaml.BaseLoader):
    def construct_mapping(self, node, deep=False):
        pairs = super().construct_pairs(node, deep)
        if any(not isinstance(key, str) for key, _value in pairs):
            raise invalid()
        return unique_mapping(pairs)


def load_yolo_config(data: bytes) -> dict:
    for index, token in enumerate(yaml.scan(data)):
        if index >= 20_000 or isinstance(token, (yaml.AliasToken, yaml.AnchorToken, yaml.TagToken)):
            raise invalid()
    return as_mapping(yaml.load(data, Loader=DatasetYamlLoader))


def relative_to(folder: PurePosixPath, raw: str) -> str:
    reference = safe_path(raw.removeprefix('./').removesuffix('/'))
    return str(folder / reference)


def image_path(name: str) -> bool:
    return PurePosixPath(name).suffix.lower() in SUFFIXES


def split_images(members: Members, root: PurePosixPath, value: str) -> list[str]:
    path = relative_to(root, value)
    if path in members.files and path.lower().endswith('.txt'):
        lines = members.read(path, SOURCE_TEXT_LIMIT).decode('utf-8-sig').splitlines()
        result = [relative_to(PurePosixPath(path).parent, line.strip()) for line in lines if line.strip()]
    else:
        result = sorted(name for name in members.files if name.startswith(path + '/') and image_path(name))
    if not result or any(name not in members.files for name in result):
        raise ApiError(422, 'import_missing_file')
    if any(not image_path(name) for name in result):
        raise ApiError(422, 'unsupported_image')
    return result


def yolo_label_path(name: str) -> str:
    parts = list(PurePosixPath(name).parts)
    if 'images' not in parts[:-1]:
        raise invalid()
    parts[len(parts) - 1 - parts[::-1].index('images')] = 'labels'
    return str(PurePosixPath(*parts).with_suffix('.txt'))


def read_yolo(members: Members) -> ImportDataset:
    configs = [name for name in members.files if PurePosixPath(name).suffix.lower() in {'.yaml', '.yml'}]
    preferred = [name for name in configs if PurePosixPath(name).stem.lower() in {'data', 'dataset'}]
    configs = preferred or configs
    if len(configs) != 1:
        raise invalid()
    config = load_yolo_config(members.read(configs[0], SOURCE_TEXT_LIMIT))
    root = PurePosixPath(configs[0]).parent
    base = as_text(config.get('path', '.'))
    if base not in {'', '.', './'}:
        root = PurePosixPath(relative_to(root, base))
    names = config.get('names')
    if isinstance(names, dict):
        if set(names) != {str(index) for index in range(len(names))}:
            raise invalid()
        names = [names[str(index)] for index in range(len(names))]
    labels = label_names(as_list(names))
    if 'nc' in config and config['nc'] != str(len(labels)):
        raise invalid()
    images: dict[str, ImportImage] = {}
    used_labels: set[str] = set()
    box_count = 0
    for split, value in config.items():
        if split not in {'train', 'val', 'test'} or value in ('', None):
            continue
        paths = value if isinstance(value, list) else [value]
        for source in paths:
            for name in split_images(members, root, as_text(source)):
                label_file = yolo_label_path(name)
                if name in images or label_file in used_labels:
                    raise invalid()
                used_labels.add(label_file)
                record = images[name] = ImportImage(name, SPLITS[split])
                if label_file not in members.files:
                    continue  # YOLO permits omitted labels for images without objects.
                for line in members.read(label_file, SOURCE_TEXT_LIMIT).decode('utf-8-sig').splitlines():
                    if not line.strip():
                        continue
                    columns = line.split()
                    if len(columns) != 5 or not re.fullmatch(r'[0-9]{1,4}', columns[0]) or int(columns[0]) >= len(labels):
                        raise invalid()
                    x, y, width, height = map(float, columns[1:])
                    if not all(isfinite(value) and 0 <= value <= 1 for value in (x, y, width, height)):
                        raise invalid()
                    box_count += 1
                    if box_count > MAX_BOXES:
                        raise ApiError(413, 'import_limit')
                    record.add_box(ImportBox(labels[int(columns[0])], (x - width / 2, y - height / 2, width, height)))
    orphan_labels = any(name.endswith('.txt') and 'labels' in PurePosixPath(name).parts[:-1] and name not in used_labels
                        for name in members.files)
    if orphan_labels:
        raise invalid()
    return ImportDataset(labels, list(images.values()))


def split_hint(parts: tuple[str, ...]) -> AssetSplit:
    hints = {SPLITS[match[1]] for part in parts
             if (match := re.fullmatch(r'(train|val|valid|validation|test)(?:\d{4})?', part.lower()))}
    if len(hints) > 1:
        raise invalid()
    return next(iter(hints), 'unassigned')


def coco_image_path(members: Members, manifest: PurePosixPath, reference: str) -> str:
    reference = safe_path(reference.removeprefix('./'))
    roots = [PurePosixPath(), manifest.parent]
    if manifest.parent.name.lower() == 'annotations':
        project_root = manifest.parent.parent
        roots.extend((project_root, project_root / 'images'))
        if manifest.stem.startswith('instances_'):
            split_directory = manifest.stem.removeprefix('instances_')
            roots.extend((project_root / split_directory, project_root / 'images' / split_directory))
    matches = {str(root / reference) for root in roots if str(root / reference) in members.files}
    if len(matches) != 1:
        raise ApiError(422, 'import_missing_file' if not matches else 'invalid_import_annotations')
    return matches.pop()


def read_coco(members: Members) -> ImportDataset:
    manifests = sorted(name for name in members.files if PurePosixPath(name).suffix.lower() == '.json'
                       and (PurePosixPath(name).stem.startswith('instances_')
                            or PurePosixPath(name).name in {'_annotations.coco.json', 'annotations.json', 'coco.json'}))
    if not manifests:
        manifests = [name for name in members.files if PurePosixPath(name).suffix.lower() == '.json']
        if len(manifests) != 1:
            raise invalid()
    images: dict[str, ImportImage] = {}
    names: dict[str, str] = {}
    box_count = 0
    # Bound total JSON processed even when several manifests are present.
    if sum(members.files[name].file_size for name in manifests) > 2 * COCO_JSON_LIMIT:
        raise ApiError(413, 'import_limit')
    for name in manifests:
        manifest = PurePosixPath(name)
        data = as_mapping(json.loads(members.read(name, COCO_JSON_LIMIT).decode('utf-8-sig'), object_pairs_hook=unique_mapping))
        categories = [as_mapping(item) for item in as_list(data.get('categories'))]
        labels = label_names([category.get('name') for category in categories])
        category_ids = unique_mapping([(as_id(category.get('id')), label) for category, label in zip(categories, labels, strict=True)])
        for label in labels:
            if names.setdefault(label.casefold(), label) != label:
                raise ApiError(422, 'duplicate_label')
        if len(names) > MAX_LABELS:
            raise ApiError(413, 'import_limit')
        records: dict[int, ImportImage] = {}
        for item in as_list(data.get('images')):
            item = as_mapping(item)
            asset = as_id(item.get('id'))
            path = coco_image_path(members, manifest, as_text(item.get('file_name')))
            if not image_path(path):
                raise ApiError(422, 'unsupported_image')
            if path in images or asset in records:
                raise invalid()
            dimensions = (as_id(item.get('width')), as_id(item.get('height')))
            split = split_hint((*manifest.parts[:-1], manifest.stem.removeprefix('instances_'), *PurePosixPath(path).parts[:-1]))
            images[path] = records[asset] = ImportImage(path, split, dimensions)
        annotations = as_list(data.get('annotations'))
        box_count += len(annotations)
        if box_count > MAX_BOXES:
            raise ApiError(413, 'import_limit')
        seen: set[int] = set()
        for item in annotations:
            item = as_mapping(item)
            identifier = as_id(item.get('id'))
            coordinates = as_list(item.get('bbox'))
            image = records.get(as_id(item.get('image_id')))
            label = category_ids.get(as_id(item.get('category_id')))
            if (identifier in seen or image is None or label is None or item.get('iscrowd', 0) != 0 or len(coordinates) != 4
                    or any(type(value) not in {int, float} or not isfinite(value) for value in coordinates)):
                raise invalid()
            seen.add(identifier)
            x, y, width, height = coordinates
            image.add_box(ImportBox(label, (x, y, width, height)))
    return ImportDataset(list(names.values()), list(images.values()))

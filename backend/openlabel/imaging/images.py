from struct import unpack_from

import cv2
import numpy as np

from openlabel.api.errors import ApiError


MAX_PIXELS = 40_000_000
THUMBNAIL_EDGE = 320
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
JPEG_FRAMES = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}


def image_dimensions(data: bytes, suffix: str) -> tuple[int, int]:
    if suffix == ".png" and data.startswith(PNG_SIGNATURE):
        if len(data) >= 33 and data[8:16] == b"\0\0\0\rIHDR":
            return unpack_from(">II", data, 16)
    if suffix == ".jpg" and data.startswith(b"\xff\xd8"):
        position = 2
        while position + 3 < len(data) and data[position] == 0xFF:
            position += 1
            marker = data[position]
            if marker == 0xFF:
                position -= 1
                while position + 1 < len(data) and data[position + 1] == 0xFF:
                    position += 1
                continue
            position += 1
            if marker in {0, 0xD8, 0xD9, 0xDA} or position + 2 > len(data):
                break
            length = int.from_bytes(data[position:position + 2], "big")
            if length < 2 or position + length > len(data):
                break
            if marker in JPEG_FRAMES and length >= 8:
                height, width = unpack_from(">HH", data, position + 3)
                return width, height
            position += length
    raise ApiError(422, "invalid_image")


def checked_dimensions(data: bytes, suffix: str) -> tuple[int, int]:
    width, height = image_dimensions(data, suffix)
    if min(width, height) <= 0:
        raise ApiError(422, "invalid_image")
    if width * height > MAX_PIXELS:
        raise ApiError(413, "pixel_limit")
    return width, height


def prepare_image(data: bytes, suffix: str, dimensions: tuple[int, int], *, orient: bool = True) -> tuple[np.ndarray, np.ndarray]:
    width, height = dimensions

    # IMREAD_COLOR applies JPEG EXIF orientation. PNG uses UNCHANGED for alpha and bit depth.
    flags = cv2.IMREAD_UNCHANGED if suffix == ".png" else cv2.IMREAD_COLOR
    if suffix == ".jpg" and not orient:
        flags |= cv2.IMREAD_IGNORE_ORIENTATION
    try:
        image = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), flags)
    except cv2.error as error:
        raise ApiError(422, "invalid_image") from error
    if image is None or sorted(image.shape[:2]) != sorted((width, height)):
        raise ApiError(422, "invalid_image")

    height, width = image.shape[:2]
    scale = min(1.0, THUMBNAIL_EDGE / max(height, width))
    if scale == 1:
        return image, image
    size = (max(1, round(width * scale)), max(1, round(height * scale)))
    return image, cv2.resize(image, size, interpolation=cv2.INTER_AREA)


def encode_image(image: np.ndarray, suffix: str) -> np.ndarray:
    options = [cv2.IMWRITE_JPEG_QUALITY, 95] if suffix == ".jpg" else []
    encoded, buffer = cv2.imencode(suffix, image, options)
    if not encoded:
        raise ApiError(422, "invalid_image")
    return buffer

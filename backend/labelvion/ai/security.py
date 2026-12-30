from pathlib import Path
import struct

from labelvion.api.errors import ApiError


MAX_CUSTOM_ONNX_BYTES = 512 * 1024 * 1024
MAX_TOKENIZER_BYTES = 64 * 1024 * 1024
MAX_CONFIG_BYTES = 16 * 1024 * 1024

ALLOWED_ONNX_DOMAINS = frozenset({"", "ai.onnx", "ai.onnx.ml", "com.microsoft"})
FORBIDDEN_SUFFIXES = frozenset({
    ".py", ".pyc", ".pyo", ".pkl", ".pickle", ".pt", ".pth", ".ckpt",
    ".exe", ".dll", ".so", ".dylib", ".bat", ".cmd", ".ps1", ".sh", ".zip", ".tar",
})


def is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def ensure_contained(root: Path, target: Path) -> Path:
    resolved_root = root.resolve()
    if is_link(target):
        raise ApiError(400, "unsafe_model_path")
    resolved = target.resolve()
    try:
        resolved.relative_to(resolved_root)
    except ValueError as error:
        raise ApiError(400, "unsafe_model_path") from error
    return resolved


def validate_upload_filename(filename: str, allowed_suffixes: frozenset[str]) -> str:
    clean = filename.replace("\\", "/").rsplit("/", 1)[-1].strip()
    if not clean or clean in {".", ".."} or any(ord(ch) < 32 for ch in clean):
        raise ApiError(422, "invalid_model_filename")
    suffix = Path(clean).suffix.lower()
    if suffix in FORBIDDEN_SUFFIXES or suffix not in allowed_suffixes:
        raise ApiError(422, "unsupported_model_format")
    return clean


def _read_varint(buf: memoryview, pos: int, end: int) -> tuple[int, int]:
    shift = 0
    result = 0
    while pos < end:
        byte = buf[pos]
        pos += 1
        result |= (byte & 0x7F) << shift
        if not (byte & 0x80):
            return result, pos
        shift += 7
        if shift > 63:
            raise ValueError("Malformed protobuf varint.")
    raise ValueError("Truncated protobuf varint.")


def _iter_proto_fields(buf: memoryview, start: int, end: int):
    pos = start
    while pos < end:
        tag, pos = _read_varint(buf, pos, end)
        field_num = tag >> 3
        wire_type = tag & 0x07
        if wire_type == 0:
            value, pos = _read_varint(buf, pos, end)
            yield field_num, wire_type, value
        elif wire_type == 1:
            if pos + 8 > end:
                raise ValueError("Truncated 64-bit protobuf field.")
            yield field_num, wire_type, buf[pos : pos + 8]
            pos += 8
        elif wire_type == 2:
            length, pos = _read_varint(buf, pos, end)
            if pos + length > end:
                raise ValueError("Truncated length-delimited protobuf field.")
            yield field_num, wire_type, (pos, pos + length)
            pos += length
        elif wire_type == 5:
            if pos + 4 > end:
                raise ValueError("Truncated 32-bit protobuf field.")
            yield field_num, wire_type, buf[pos : pos + 4]
            pos += 4
        else:
            raise ValueError(f"Unsupported protobuf wire type {wire_type}.")


def _inspect_tensor_for_external(buf: memoryview, start: int, end: int) -> bool:
    for field_num, wire_type, val in _iter_proto_fields(buf, start, end):
        # TensorProto: field 13 = external_data (repeated StringStringEntryProto), field 14 = data_location (1=EXTERNAL)
        if field_num == 13 and wire_type == 2:
            return True
        if field_num == 14 and wire_type == 0 and int(val) == 1:
            return True
    return False


def _inspect_graph_for_external(buf: memoryview, start: int, end: int, depth: int = 0) -> bool:
    if depth > 4:
        return False
    for field_num, wire_type, val in _iter_proto_fields(buf, start, end):
        if wire_type != 2:
            continue
        sub_start, sub_end = val
        # GraphProto: field 5 = initializer (TensorProto), field 1 = node (NodeProto)
        if field_num == 5 and _inspect_tensor_for_external(buf, sub_start, sub_end):
            return True
        if field_num == 1:
            # NodeProto: field 5 = attribute (AttributeProto)
            for n_field, n_wire, n_val in _iter_proto_fields(buf, sub_start, sub_end):
                if n_field == 5 and n_wire == 2:
                    a_start, a_end = n_val
                    for a_field, a_wire, a_val in _iter_proto_fields(buf, a_start, a_end):
                        # AttributeProto: field 5 = t (TensorProto), field 6 = g (GraphProto), field 10 = tensors, field 11 = graphs
                        if a_field in {5, 10} and a_wire == 2 and _inspect_tensor_for_external(buf, a_val[0], a_val[1]):
                            return True
                        if a_field in {6, 11} and a_wire == 2 and _inspect_graph_for_external(buf, a_val[0], a_val[1], depth + 1):
                            return True
    return False


def inspect_onnx_bytes(data: bytes, *, allow_external_data: bool = False) -> dict[str, object]:
    """Validate ONNX ModelProto structure, block custom operator domains and external tensor refs."""
    if len(data) < 16:
        raise ApiError(422, "invalid_onnx_file")
    if len(data) > MAX_CUSTOM_ONNX_BYTES:
        raise ApiError(413, "model_file_too_large")
    # Reject obvious non-ONNX executable / pickle / archive magic headers
    if data[:2] in {b"MZ", b"PK", b"\x80\x02", b"\x80\x03", b"\x80\x04", b"\x80\x05"} or data[:4] == b"\x7fELF":
        raise ApiError(422, "invalid_onnx_file")

    view = memoryview(data)
    ir_version: int | None = None
    has_graph = False
    domains: set[str] = set()
    has_external = False
    try:
        for field_num, wire_type, val in _iter_proto_fields(view, 0, len(view)):
            # ModelProto: 1=ir_version (varint), 7=graph (GraphProto), 8=opset_import (OperatorSetIdProto)
            if field_num == 1 and wire_type == 0:
                ir_version = int(val)
            elif field_num == 7 and wire_type == 2:
                has_graph = True
                if not allow_external_data and _inspect_graph_for_external(view, val[0], val[1]):
                    has_external = True
            elif field_num == 8 and wire_type == 2:
                domain = ""
                for o_field, o_wire, o_val in _iter_proto_fields(view, val[0], val[1]):
                    if o_field == 1 and o_wire == 2:
                        domain = bytes(view[o_val[0] : o_val[1]]).decode("utf-8", errors="strict")
                domains.add(domain)
    except (ValueError, UnicodeDecodeError, struct.error) as error:
        raise ApiError(422, "invalid_onnx_file") from error

    if ir_version is None or ir_version <= 0 or ir_version > 100 or not has_graph:
        raise ApiError(422, "invalid_onnx_file")
    if has_external and not allow_external_data:
        raise ApiError(422, "external_data_not_allowed")
    disallowed = [domain for domain in domains if domain not in ALLOWED_ONNX_DOMAINS]
    if disallowed:
        raise ApiError(422, "custom_onnx_operators_not_allowed")
    return {"ir_version": ir_version, "domains": sorted(domains)}

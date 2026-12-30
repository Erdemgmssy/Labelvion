"""Pure-Python ONNX ModelProto builder for genuine runnable ONNX Runtime unit tests."""

import json
import struct
from typing import Sequence


def _varint(val: int) -> bytes:
    out = bytearray()
    v = int(val)
    if v < 0:
        v &= (1 << 64) - 1
    while True:
        b = v & 0x7F
        v >>= 7
        if v:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)


def _field_varint(num: int, val: int) -> bytes:
    return _varint((num << 3) | 0) + _varint(val)


def _field_bytes(num: int, payload: bytes) -> bytes:
    return _varint((num << 3) | 2) + _varint(len(payload)) + payload


def _field_str(num: int, text: str) -> bytes:
    return _field_bytes(num, text.encode("utf-8"))


def _tensor_proto_float(name: str, dims: Sequence[int], values: Sequence[float]) -> bytes:
    parts = [b"".join(_field_varint(1, d) for d in dims)]
    parts.append(_field_varint(2, 1))  # FLOAT = 1
    parts.append(_field_str(8, name))
    raw = struct.pack(f"<{len(values)}f", *values)
    parts.append(_field_bytes(9, raw))  # raw_data
    return b"".join(parts)


def _tensor_proto_int64(name: str, dims: Sequence[int], values: Sequence[int]) -> bytes:
    parts = [b"".join(_field_varint(1, d) for d in dims)]
    parts.append(_field_varint(2, 7))  # INT64 = 7
    parts.append(_field_str(8, name))
    raw = struct.pack(f"<{len(values)}q", *values)
    parts.append(_field_bytes(9, raw))
    return b"".join(parts)


def _value_info_tensor(name: str, elem_type: int, dims: Sequence[int | str]) -> bytes:
    dim_msgs = []
    for d in dims:
        if isinstance(d, int):
            dim_msgs.append(_field_bytes(1, _field_varint(1, d)))
        else:
            dim_msgs.append(_field_bytes(1, _field_str(2, d)))
    shape = b"".join(dim_msgs)
    tensor_type = _field_varint(1, elem_type) + _field_bytes(2, shape)
    type_proto = _field_bytes(1, tensor_type)
    return _field_str(1, name) + _field_bytes(2, type_proto)


def _node(op_type: str, inputs: Sequence[str], outputs: Sequence[str], attrs: Sequence[bytes] = (), domain: str = "") -> bytes:
    parts = []
    for item in inputs:
        parts.append(_field_str(1, item))
    for item in outputs:
        parts.append(_field_str(2, item))
    parts.append(_field_str(4, op_type))
    for attr in attrs:
        parts.append(_field_bytes(5, attr))
    if domain:
        parts.append(_field_str(7, domain))
    return b"".join(parts)


def _attr_tensor(name: str, tensor_proto: bytes) -> bytes:
    # AttributeProto: 1=name, 5=t (TensorProto), 20=type (4=TENSOR)
    return _field_str(1, name) + _field_bytes(5, tensor_proto) + _field_varint(20, 4)


def _build_model(
    graph_nodes: Sequence[bytes],
    graph_inputs: Sequence[bytes],
    graph_outputs: Sequence[bytes],
    initializers: Sequence[bytes] = (),
    opset_domain: str = "",
    opset_version: int = 13,
) -> bytes:
    graph_parts = []
    for n in graph_nodes:
        graph_parts.append(_field_bytes(1, n))
    graph_parts.append(_field_str(2, "openlabel_test_graph"))
    for init in initializers:
        graph_parts.append(_field_bytes(5, init))
    for inp in graph_inputs:
        graph_parts.append(_field_bytes(11, inp))
    for out in graph_outputs:
        graph_parts.append(_field_bytes(12, out))
    graph = b"".join(graph_parts)
    opset = (_field_str(1, opset_domain) if opset_domain else b"") + _field_varint(2, opset_version)
    return _field_varint(1, 7) + _field_bytes(7, graph) + _field_bytes(8, opset)


def build_constant_classifier_onnx(logits: Sequence[float] = (0.1, 3.2, -0.5), size: int = 32) -> bytes:
    """Valid ONNX image classifier: input pixel_values [1, 3, H, W] -> logits [1, C]."""
    const_tensor = _tensor_proto_float("const_logits", [1, len(logits)], logits)
    node = _node("Constant", [], ["logits"], [_attr_tensor("value", const_tensor)])
    inp = _value_info_tensor("pixel_values", 1, [1, 3, size, size])
    out = _value_info_tensor("logits", 1, [1, len(logits)])
    return _build_model([node], [inp], [out])


def build_constant_rtdetr_onnx(num_classes: int = 3) -> bytes:
    """Valid ONNX RT-DETR detector returning 2 queries (1 high-confidence box, 1 low)."""
    logits_vals = [3.0, -3.0, -3.0, -4.0, -4.0, -4.0] if num_classes == 3 else [3.0] + [-3.0] * (2 * num_classes - 1)
    boxes_vals = [0.5, 0.5, 0.4, 0.4, 0.1, 0.1, 0.1, 0.1]
    n1 = _node("Constant", [], ["logits"], [_attr_tensor("value", _tensor_proto_float("l", [1, 2, num_classes], logits_vals))])
    n2 = _node("Constant", [], ["pred_boxes"], [_attr_tensor("value", _tensor_proto_float("b", [1, 2, 4], boxes_vals))])
    inp = _value_info_tensor("pixel_values", 1, [1, 3, 64, 64])
    out1 = _value_info_tensor("logits", 1, [1, 2, num_classes])
    out2 = _value_info_tensor("pred_boxes", 1, [1, 2, 4])
    return _build_model([n1, n2], [inp], [out1, out2])


def build_constant_yolo_onnx(size: int = 64) -> bytes:
    """Valid ONNX YOLO detector returning [1, 2, 6] xyxy_score_cls detections."""
    vals = [
        10.0, 12.0, 50.0, 52.0, 0.91, 0.0,
        2.0, 2.0, 8.0, 8.0, 0.12, 1.0,
    ]
    node = _node("Constant", [], ["detections"], [_attr_tensor("value", _tensor_proto_float("d", [1, 2, 6], vals))])
    inp = _value_info_tensor("images", 1, [1, 3, size, size])
    out = _value_info_tensor("detections", 1, [1, 2, 6])
    return _build_model([node], [inp], [out])


def build_constant_mask_onnx(size: int = 32) -> bytes:
    """Valid ONNX segmentation model returning a centered square mask [1, 1, size, size]."""
    vals = []
    for y in range(size):
        for x in range(size):
            vals.append(4.0 if (8 <= x <= 24 and 8 <= y <= 24) else -4.0)
    node = _node("Constant", [], ["mask"], [_attr_tensor("value", _tensor_proto_float("m", [1, 1, size, size], vals))])
    inp = _value_info_tensor("pixel_values", 1, [1, 3, size, size])
    out = _value_info_tensor("mask", 1, [1, 1, size, size])
    return _build_model([node], [inp], [out])


def build_constant_text_classifier_onnx(logits: Sequence[float] = (0.2, 2.8, -0.4)) -> bytes:
    """Valid ONNX text classifier accepting input_ids + attention_mask -> logits [1, C]."""
    node = _node("Constant", [], ["logits"], [_attr_tensor("value", _tensor_proto_float("l", [1, len(logits)], logits))])
    in1 = _value_info_tensor("input_ids", 7, [1, "seq"])
    in2 = _value_info_tensor("attention_mask", 7, [1, "seq"])
    out = _value_info_tensor("logits", 1, [1, len(logits)])
    return _build_model([node], [in1, in2], [out])


def build_constant_ner_onnx(seq_len: int = 6, tag_pattern: Sequence[int] = (0, 1, 2, 0, 3, 0), num_tags: int = 5) -> bytes:
    """Valid ONNX NER model returning [1, seq_len, num_tags] logits."""
    vals: list[float] = []
    for idx in range(seq_len):
        chosen = tag_pattern[idx] if idx < len(tag_pattern) else 0
        for tag in range(num_tags):
            vals.append(5.0 if tag == chosen else -3.0)
    node = _node("Constant", [], ["logits"], [_attr_tensor("value", _tensor_proto_float("ner", [1, seq_len, num_tags], vals))])
    in1 = _value_info_tensor("input_ids", 7, [1, "seq"])
    in2 = _value_info_tensor("attention_mask", 7, [1, "seq"])
    out = _value_info_tensor("logits", 1, [1, seq_len, num_tags])
    return _build_model([node], [in1, in2], [out])


def build_malicious_external_data_onnx() -> bytes:
    """ONNX model referencing an external tensor file (must be rejected for custom imports)."""
    kv = _field_str(1, "location") + _field_str(2, "../../Windows/win.ini")
    ext_tensor = _field_varint(1, 1) + _field_varint(2, 1) + _field_str(8, "w") + _field_bytes(13, kv) + _field_varint(14, 1)
    node = _node("Identity", ["w"], ["y"])
    inp = _value_info_tensor("x", 1, [1])
    out = _value_info_tensor("y", 1, [1])
    return _build_model([node], [inp], [out], initializers=[ext_tensor])


def build_custom_domain_onnx() -> bytes:
    """ONNX model using a disallowed custom operator domain."""
    node = _node("EvilOp", ["x"], ["y"], domain="com.untrusted.custom")
    inp = _value_info_tensor("x", 1, [1])
    out = _value_info_tensor("y", 1, [1])
    return _build_model([node], [inp], [out], opset_domain="com.untrusted.custom", opset_version=1)


def build_minimal_wordlevel_tokenizer_json(vocab: dict[str, int] | None = None) -> bytes:
    """Valid Rust tokenizers.Tokenizer JSON (Whitespace pre-tokenizer + WordLevel model)."""
    tokens = vocab or {
        "[UNK]": 0,
        "Ayşe": 1,
        "İstanbul'da": 2,
        "çalışıyor": 3,
        "🚀": 4,
        "Ankara": 5,
        "OpenLabel": 6,
        "harika": 7,
        "Great": 8,
        "local": 9,
        "software!": 10,
        "is": 11,
        "a": 12,
        "annotation": 13,
        "tool.": 14,
        "This": 15,
        "text": 16,
        "about": 17,
    }
    doc = {
        "version": "1.0",
        "truncation": None,
        "padding": None,
        "added_tokens": [],
        "normalizer": None,
        "pre_tokenizer": {"type": "WhitespaceSplit"},
        "post_processor": None,
        "decoder": None,
        "model": {
            "type": "WordLevel",
            "vocab": tokens,
            "unk_token": "[UNK]",
        },
    }
    return json.dumps(doc, ensure_ascii=False).encode("utf-8")

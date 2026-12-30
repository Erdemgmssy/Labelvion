import time
from typing import Any

import cv2
import numpy as np

from openlabel.ai.adapters.base import (
    AdapterValidationResult,
    ModelAdapter,
    PredictionItem,
    inspect_sessions,
    resolve_id2label,
    sigmoid,
    softmax,
)
from openlabel.ai.manifest import ModelManifest
from openlabel.ai.runtime import LoadedModelBundle
from openlabel.api.annotations import MAX_POLYGON_POINTS, polygon_area, polygon_bounds


def _prepare_nchw_image(image_bgr: np.ndarray, manifest: ModelManifest, default_size: tuple[int, int]) -> np.ndarray:
    pre = manifest.preprocessing
    width = pre.input_width or default_size[0]
    height = pre.input_height or default_size[1]
    resized = cv2.resize(image_bgr, (width, height), interpolation=cv2.INTER_LINEAR)
    if pre.color_format == "RGB":
        resized = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
    arr = resized.astype(np.float32) * float(pre.scale)
    mean = np.array(pre.mean if len(pre.mean) == 3 else [0.0, 0.0, 0.0], dtype=np.float32)
    std = np.array(pre.std if len(pre.std) == 3 else [1.0, 1.0, 1.0], dtype=np.float32)
    std = np.where(std == 0, 1.0, std)
    arr = (arr - mean) / std
    nchw = np.transpose(arr, (2, 0, 1))[None, ...]
    if pre.input_dtype == "uint8":
        return np.clip(nchw, 0, 255).astype(np.uint8)
    return nchw.astype(np.float32)


def _clamp_box(x1: float, y1: float, x2: float, y2: float, img_w: int, img_h: int) -> tuple[float, float, float, float] | None:
    cx1 = max(0.0, min(float(img_w), float(x1)))
    cy1 = max(0.0, min(float(img_h), float(y1)))
    cx2 = max(0.0, min(float(img_w), float(x2)))
    cy2 = max(0.0, min(float(img_h), float(y2)))
    w = round(cx2 - cx1, 2)
    h = round(cy2 - cy1, 2)
    if w < 1.0 or h < 1.0:
        return None
    x = round(cx1, 2)
    y = round(cy1, 2)
    if x + w > img_w:
        w = round(img_w - x, 2)
    if y + h > img_h:
        h = round(img_h - y, 2)
    if w < 1.0 or h < 1.0:
        return None
    return x, y, w, h


def _nms_boxes(boxes: np.ndarray, scores: np.ndarray, iou_threshold: float) -> list[int]:
    if len(boxes) == 0:
        return []
    x1 = boxes[:, 0]
    y1 = boxes[:, 1]
    x2 = boxes[:, 2]
    y2 = boxes[:, 3]
    areas = np.maximum(0.0, x2 - x1) * np.maximum(0.0, y2 - y1)
    order = np.argsort(scores)[::-1]
    keep: list[int] = []
    while order.size > 0:
        idx = int(order[0])
        keep.append(idx)
        if order.size == 1:
            break
        rest = order[1:]
        xx1 = np.maximum(x1[idx], x1[rest])
        yy1 = np.maximum(y1[idx], y1[rest])
        xx2 = np.minimum(x2[idx], x2[rest])
        yy2 = np.minimum(y2[idx], y2[rest])
        inter = np.maximum(0.0, xx2 - xx1) * np.maximum(0.0, yy2 - yy1)
        union = areas[idx] + areas[rest] - inter
        iou = np.where(union > 0, inter / union, 0.0)
        order = rest[iou <= iou_threshold]
    return keep


def mask_to_polygon(mask: np.ndarray, img_w: int, img_h: int, epsilon: float = 2.0) -> tuple[list[list[float]], tuple[float, float, float, float]] | None:
    if mask.ndim > 2:
        mask = np.squeeze(mask)
    if mask.ndim != 2:
        return None
    if mask.shape[0] != img_h or mask.shape[1] != img_w:
        mask = cv2.resize(mask.astype(np.float32), (img_w, img_h), interpolation=cv2.INTER_LINEAR)
    binary = (mask > 0.0).astype(np.uint8) * 255
    contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    largest = max(contours, key=cv2.contourArea)
    if cv2.contourArea(largest) < 4.0:
        return None
    approx = cv2.approxPolyDP(largest, max(0.5, float(epsilon)), True)
    pts = approx.reshape(-1, 2)
    if len(pts) < 3:
        pts = largest.reshape(-1, 2)
    if len(pts) > MAX_POLYGON_POINTS:
        step = max(1, len(pts) // MAX_POLYGON_POINTS)
        pts = pts[::step][:MAX_POLYGON_POINTS]
    points = [
        [
            round(max(0.0, min(float(img_w), float(px))), 2),
            round(max(0.0, min(float(img_h), float(py))), 2),
        ]
        for px, py in pts
    ]
    if len(points) < 3 or polygon_area(points) <= 0.0:
        return None
    min_x, min_y, width, height = polygon_bounds(points)
    if width <= 0.0 or height <= 0.0:
        return None
    return points, (round(min_x, 4), round(min_y, 4), round(width, 4), round(height, 4))


class RtDetrAdapter(ModelAdapter):
    adapter_id = "rtdetr_det"
    display_name = "RT-DETR Object Detection (ONNX)"
    supported_tasks = frozenset({"object_detection"})

    def predict_image(
        self,
        manifest: ModelManifest,
        bundle: LoadedModelBundle,
        image_bgr: np.ndarray,
        *,
        threshold: float,
        candidate_labels: list[str] | None = None,
        prompt: dict[str, Any] | None = None,
    ) -> list[PredictionItem]:
        session = bundle.sessions["model"]
        img_h, img_w = image_bgr.shape[:2]
        tensor = _prepare_nchw_image(image_bgr, manifest, (640, 640))
        inputs_meta = session.get_inputs()
        feed: dict[str, Any] = {}
        for meta in inputs_meta:
            name = meta.name
            if "size" in name.lower():
                feed[name] = np.array([[img_w, img_h]], dtype=np.int64)
            else:
                feed[name] = tensor
        outputs = session.run(None, feed)
        output_names = [item.name for item in session.get_outputs()]
        out_map = dict(zip(output_names, outputs))
        id2label = resolve_id2label(manifest, bundle.config)
        results: list[PredictionItem] = []

        if "logits" in out_map and "pred_boxes" in out_map:
            logits = np.asarray(out_map["logits"])[0]
            boxes = np.asarray(out_map["pred_boxes"])[0]
            probs = sigmoid(logits) if (logits.min() < 0.0 or logits.max() > 1.0) else logits
            class_ids = np.argmax(probs, axis=-1)
            scores = np.max(probs, axis=-1)
            for idx in np.argsort(scores)[::-1]:
                score = float(scores[idx])
                if score < threshold:
                    break
                cx, cy, bw, bh = boxes[idx]
                x1 = (float(cx) - float(bw) * 0.5) * img_w
                y1 = (float(cy) - float(bh) * 0.5) * img_h
                x2 = (float(cx) + float(bw) * 0.5) * img_w
                y2 = (float(cy) + float(bh) * 0.5) * img_h
                clamped = _clamp_box(x1, y1, x2, y2, img_w, img_h)
                if clamped is None:
                    continue
                x, y, w, h = clamped
                label = id2label.get(int(class_ids[idx]), f"class_{int(class_ids[idx])}")
                results.append(
                    PredictionItem(
                        task_type="object_detection",
                        label=label,
                        confidence=round(min(1.0, max(0.0, score)), 4),
                        payload={"x": x, "y": y, "width": w, "height": h},
                        model_id=manifest.id,
                        model_version=manifest.version,
                    )
                )
        elif len(outputs) >= 3:
            labels_arr = np.asarray(outputs[0]).reshape(-1)
            boxes_arr = np.asarray(outputs[1]).reshape(-1, 4)
            scores_arr = np.asarray(outputs[2]).reshape(-1)
            for cls_id, box, score in zip(labels_arr, boxes_arr, scores_arr):
                conf = float(score)
                if conf < threshold:
                    continue
                clamped = _clamp_box(box[0], box[1], box[2], box[3], img_w, img_h)
                if clamped is None:
                    continue
                x, y, w, h = clamped
                label = id2label.get(int(cls_id), f"class_{int(cls_id)}")
                results.append(
                    PredictionItem(
                        task_type="object_detection",
                        label=label,
                        confidence=round(min(1.0, max(0.0, conf)), 4),
                        payload={"x": x, "y": y, "width": w, "height": h},
                        model_id=manifest.id,
                        model_version=manifest.version,
                    )
                )
        return results[:100]

    def validate_and_test(self, manifest: ModelManifest, bundle: LoadedModelBundle) -> AdapterValidationResult:
        inputs, outputs = inspect_sessions(bundle.sessions)
        if "model" not in bundle.sessions or not inputs or len(outputs) < 2:
            return AdapterValidationResult(
                valid=False,
                inputs=inputs,
                outputs=outputs,
                provider=bundle.provider,
                error_code="incompatible_model_io",
                error_detail="RT-DETR adapter expects a model session with at least 1 input and 2 outputs (logits, pred_boxes).",
            )
        dummy = np.zeros((256, 256, 3), dtype=np.uint8)
        start = time.perf_counter()
        try:
            preds = self.predict_image(manifest, bundle, dummy, threshold=0.99)
        except Exception as exc:
            return AdapterValidationResult(
                valid=False,
                inputs=inputs,
                outputs=outputs,
                provider=bundle.provider,
                error_code="test_inference_failed",
                error_detail=str(exc)[:240],
            )
        elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
        return AdapterValidationResult(
            valid=True,
            inputs=inputs,
            outputs=outputs,
            provider=bundle.provider,
            latency_ms=elapsed_ms,
            sample_count=len(preds),
        )


class YoloDetectionAdapter(ModelAdapter):
    adapter_id = "yolo_det"
    display_name = "YOLO / YOLOX Object Detection (ONNX)"
    supported_tasks = frozenset({"object_detection"})

    def predict_image(
        self,
        manifest: ModelManifest,
        bundle: LoadedModelBundle,
        image_bgr: np.ndarray,
        *,
        threshold: float,
        candidate_labels: list[str] | None = None,
        prompt: dict[str, Any] | None = None,
    ) -> list[PredictionItem]:
        session = bundle.sessions["model"]
        img_h, img_w = image_bgr.shape[:2]
        in_w = manifest.preprocessing.input_width or 640
        in_h = manifest.preprocessing.input_height or 640
        tensor = _prepare_nchw_image(image_bgr, manifest, (in_w, in_h))
        input_name = session.get_inputs()[0].name
        raw_out = np.asarray(session.run(None, {input_name: tensor})[0])
        if raw_out.ndim == 3:
            raw_out = raw_out[0]
        if raw_out.ndim != 2:
            raise ValueError(f"Unsupported YOLO output rank: {raw_out.ndim}")

        id2label = resolve_id2label(manifest, bundle.config)
        scale_x = img_w / float(in_w)
        scale_y = img_h / float(in_h)
        boxes_xyxy: list[list[float]] = []
        scores_list: list[float] = []
        class_list: list[int] = []

        if raw_out.shape[1] == 6 and manifest.postprocessing.output_format == "xyxy_score_cls":
            for row in raw_out:
                conf = float(row[4])
                if conf < threshold:
                    continue
                boxes_xyxy.append([float(row[0]) * scale_x, float(row[1]) * scale_y, float(row[2]) * scale_x, float(row[3]) * scale_y])
                scores_list.append(conf)
                class_list.append(int(row[5]))
        else:
            # Handle both [4+C, N] (YOLOv8) and [N, 5+C] (YOLOX)
            if raw_out.shape[0] < raw_out.shape[1] and raw_out.shape[0] >= 5:
                preds = raw_out.T
                has_obj = False
            else:
                preds = raw_out
                has_obj = preds.shape[1] >= 6 and manifest.postprocessing.output_format != "cxcywh_cls"
            for row in preds:
                cx, cy, bw, bh = float(row[0]), float(row[1]), float(row[2]), float(row[3])
                if has_obj:
                    obj = float(row[4])
                    cls_scores = row[5:] * obj
                else:
                    cls_scores = row[4:]
                if cls_scores.size == 0:
                    continue
                cls_id = int(np.argmax(cls_scores))
                conf = float(cls_scores[cls_id])
                if conf < threshold:
                    continue
                x1 = (cx - bw * 0.5) * scale_x
                y1 = (cy - bh * 0.5) * scale_y
                x2 = (cx + bw * 0.5) * scale_x
                y2 = (cy + bh * 0.5) * scale_y
                boxes_xyxy.append([x1, y1, x2, y2])
                scores_list.append(conf)
                class_list.append(cls_id)

        if not boxes_xyxy:
            return []
        keep = _nms_boxes(
            np.asarray(boxes_xyxy, dtype=np.float32),
            np.asarray(scores_list, dtype=np.float32),
            manifest.postprocessing.nms_iou_threshold,
        )
        results: list[PredictionItem] = []
        for idx in keep[:100]:
            x1, y1, x2, y2 = boxes_xyxy[idx]
            clamped = _clamp_box(x1, y1, x2, y2, img_w, img_h)
            if clamped is None:
                continue
            x, y, w, h = clamped
            cls_id = class_list[idx]
            results.append(
                PredictionItem(
                    task_type="object_detection",
                    label=id2label.get(cls_id, f"class_{cls_id}"),
                    confidence=round(min(1.0, max(0.0, scores_list[idx])), 4),
                    payload={"x": x, "y": y, "width": w, "height": h},
                    model_id=manifest.id,
                    model_version=manifest.version,
                )
            )
        return results

    def validate_and_test(self, manifest: ModelManifest, bundle: LoadedModelBundle) -> AdapterValidationResult:
        inputs, outputs = inspect_sessions(bundle.sessions)
        if "model" not in bundle.sessions or not inputs or not outputs:
            return AdapterValidationResult(
                valid=False,
                inputs=inputs,
                outputs=outputs,
                provider=bundle.provider,
                error_code="incompatible_model_io",
                error_detail="YOLO adapter requires at least 1 image input tensor and 1 detection output tensor.",
            )
        dummy = np.zeros((256, 256, 3), dtype=np.uint8)
        start = time.perf_counter()
        try:
            preds = self.predict_image(manifest, bundle, dummy, threshold=0.99)
        except Exception as exc:
            return AdapterValidationResult(
                valid=False,
                inputs=inputs,
                outputs=outputs,
                provider=bundle.provider,
                error_code="test_inference_failed",
                error_detail=str(exc)[:240],
            )
        elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
        return AdapterValidationResult(
            valid=True,
            inputs=inputs,
            outputs=outputs,
            provider=bundle.provider,
            latency_ms=elapsed_ms,
            sample_count=len(preds),
        )


class ImageClassifierAdapter(ModelAdapter):
    adapter_id = "image_classifier"
    display_name = "Image Classification (MobileNetV3 / EfficientNet ONNX)"
    supported_tasks = frozenset({"image_classification"})

    def predict_image(
        self,
        manifest: ModelManifest,
        bundle: LoadedModelBundle,
        image_bgr: np.ndarray,
        *,
        threshold: float,
        candidate_labels: list[str] | None = None,
        prompt: dict[str, Any] | None = None,
    ) -> list[PredictionItem]:
        session = bundle.sessions["model"]
        tensor = _prepare_nchw_image(image_bgr, manifest, (224, 224))
        input_name = session.get_inputs()[0].name
        logits = np.asarray(session.run(None, {input_name: tensor})[0])
        if logits.ndim > 1:
            logits = logits[0]
        probs = softmax(logits.astype(np.float32))
        id2label = resolve_id2label(manifest, bundle.config)
        top_k = max(1, min(manifest.postprocessing.top_k, probs.size))
        top_indices = np.argsort(probs)[::-1][:top_k]
        results: list[PredictionItem] = []
        for idx in top_indices:
            score = float(probs[int(idx)])
            if score < threshold and results:
                continue
            if score < threshold and not results:
                continue
            raw_label = id2label.get(int(idx), f"class_{int(idx)}")
            mapped = manifest.postprocessing.label_map.get(raw_label, raw_label)
            results.append(
                PredictionItem(
                    task_type="image_classification",
                    label=mapped,
                    confidence=round(min(1.0, max(0.0, score)), 4),
                    payload={"class_index": int(idx), "raw_label": raw_label},
                    model_id=manifest.id,
                    model_version=manifest.version,
                )
            )
        return results

    def validate_and_test(self, manifest: ModelManifest, bundle: LoadedModelBundle) -> AdapterValidationResult:
        inputs, outputs = inspect_sessions(bundle.sessions)
        if "model" not in bundle.sessions or not inputs or not outputs:
            return AdapterValidationResult(
                valid=False,
                inputs=inputs,
                outputs=outputs,
                provider=bundle.provider,
                error_code="incompatible_model_io",
                error_detail="Image classifier adapter requires 1 image input and 1 logits output.",
            )
        dummy = np.zeros((224, 224, 3), dtype=np.uint8)
        start = time.perf_counter()
        try:
            preds = self.predict_image(manifest, bundle, dummy, threshold=0.0)
        except Exception as exc:
            return AdapterValidationResult(
                valid=False,
                inputs=inputs,
                outputs=outputs,
                provider=bundle.provider,
                error_code="test_inference_failed",
                error_detail=str(exc)[:240],
            )
        elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
        return AdapterValidationResult(
            valid=True,
            inputs=inputs,
            outputs=outputs,
            provider=bundle.provider,
            latency_ms=elapsed_ms,
            sample_count=len(preds),
        )


class SamSegmentationAdapter(ModelAdapter):
    adapter_id = "sam_segment"
    display_name = "Promptable Segmentation (MobileSAM / SAM 2.1 ONNX)"
    supported_tasks = frozenset({"polygon_segmentation"})
    supports_prompts = True

    def _run_mobilesam(
        self,
        manifest: ModelManifest,
        bundle: LoadedModelBundle,
        image_bgr: np.ndarray,
        prompt: dict[str, Any],
    ) -> tuple[np.ndarray, float]:
        encoder = bundle.sessions["encoder"]
        decoder = bundle.sessions["decoder"]
        img_h, img_w = image_bgr.shape[:2]
        target_len = manifest.preprocessing.input_width or 1024
        scale = target_len / float(max(img_h, img_w))
        new_w = max(1, int(round(img_w * scale)))
        new_h = max(1, int(round(img_h * scale)))
        rgb = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB)
        resized = cv2.resize(rgb, (new_w, new_h), interpolation=cv2.INTER_LINEAR)
        padded = np.zeros((target_len, target_len, 3), dtype=np.float32)
        padded[:new_h, :new_w, :] = resized.astype(np.float32)
        mean = np.array(manifest.preprocessing.mean or [123.675, 116.28, 103.53], dtype=np.float32)
        std = np.array(manifest.preprocessing.std or [58.395, 57.12, 57.375], dtype=np.float32)
        norm = (padded - mean) / std
        enc_in = encoder.get_inputs()[0]
        enc_shape = enc_in.shape
        if len(enc_shape) == 4 and enc_shape[1] == 3:
            enc_tensor = np.transpose(norm, (2, 0, 1))[None, ...].astype(np.float32)
        elif len(enc_shape) == 3:
            enc_tensor = resized.astype(np.float32)
        else:
            enc_tensor = np.transpose(norm, (2, 0, 1))[None, ...].astype(np.float32)
        embeddings = encoder.run(None, {enc_in.name: enc_tensor})[0]

        points: list[list[float]] = []
        labels: list[float] = []
        if prompt.get("box"):
            x1, y1, x2, y2 = [float(v) for v in prompt["box"]]
            points.extend([[x1 * scale, y1 * scale], [x2 * scale, y2 * scale]])
            labels.extend([2.0, 3.0])
        if prompt.get("points"):
            raw_pts = prompt["points"]
            raw_lbls = prompt.get("point_labels") or [1] * len(raw_pts)
            for pt, lbl in zip(raw_pts, raw_lbls):
                points.append([float(pt[0]) * scale, float(pt[1]) * scale])
                labels.append(float(lbl))
        if not points:
            points = [[img_w * 0.5 * scale, img_h * 0.5 * scale], [0.0, 0.0]]
            labels = [1.0, -1.0]
        elif not prompt.get("box"):
            points.append([0.0, 0.0])
            labels.append(-1.0)

        dec_feed: dict[str, Any] = {}
        for meta in decoder.get_inputs():
            name = meta.name
            if "embed" in name:
                dec_feed[name] = embeddings
            elif "point_coords" in name:
                dec_feed[name] = np.array([points], dtype=np.float32)
            elif "point_labels" in name:
                dec_feed[name] = np.array([labels], dtype=np.float32)
            elif "mask_input" == name:
                dec_feed[name] = np.zeros((1, 1, 256, 256), dtype=np.float32)
            elif "has_mask" in name:
                dec_feed[name] = np.array([0.0], dtype=np.float32)
            elif "orig_im_size" in name:
                dec_feed[name] = np.array([img_h, img_w], dtype=np.float32)
        dec_out = decoder.run(None, dec_feed)
        masks = np.asarray(dec_out[0])
        ious = np.asarray(dec_out[1]).reshape(-1) if len(dec_out) > 1 else np.array([0.75], dtype=np.float32)
        best_idx = int(np.argmax(ious))
        best_mask = masks[0, best_idx] if masks.ndim == 4 else masks[0]
        return best_mask, float(np.clip(ious[best_idx], 0.0, 1.0))

    def _run_sam21(
        self,
        manifest: ModelManifest,
        bundle: LoadedModelBundle,
        image_bgr: np.ndarray,
        prompt: dict[str, Any],
    ) -> tuple[np.ndarray, float]:
        encoder = bundle.sessions["encoder"]
        decoder = bundle.sessions["decoder"]
        img_h, img_w = image_bgr.shape[:2]
        in_w = manifest.preprocessing.input_width or 1024
        in_h = manifest.preprocessing.input_height or 1024
        tensor = _prepare_nchw_image(image_bgr, manifest, (in_w, in_h))
        enc_in_name = encoder.get_inputs()[0].name
        enc_outs = encoder.run(None, {enc_in_name: tensor})
        enc_out_names = [o.name for o in encoder.get_outputs()]
        enc_map = dict(zip(enc_out_names, enc_outs))

        sx = in_w / float(img_w)
        sy = in_h / float(img_h)
        has_box = bool(prompt.get("box"))
        has_points = bool(prompt.get("points"))
        if has_points:
            pts = prompt["points"]
            lbls = prompt.get("point_labels") or [1] * len(pts)
            scaled_pts = [[float(p[0]) * sx, float(p[1]) * sy] for p in pts]
            pts_arr = np.array([[scaled_pts]], dtype=np.float32)
            lbls_arr = np.array([[lbls]], dtype=np.int64)
        elif has_box:
            pts_arr = np.zeros((1, 1, 0, 2), dtype=np.float32)
            lbls_arr = np.zeros((1, 1, 0), dtype=np.int64)
        else:
            pts_arr = np.array([[[[img_w * 0.5 * sx, img_h * 0.5 * sy]]]], dtype=np.float32)
            lbls_arr = np.array([[[1]]], dtype=np.int64)

        dec_feed: dict[str, Any] = {}
        for meta in decoder.get_inputs():
            name = meta.name
            if name in enc_map:
                dec_feed[name] = enc_map[name]
            elif "point" in name and "label" not in name:
                dec_feed[name] = pts_arr
            elif "label" in name:
                dec_feed[name] = lbls_arr
            elif "box" in name:
                if has_box:
                    b = [float(v) for v in prompt["box"]]
                    dec_feed[name] = np.array([[[b[0] * sx, b[1] * sy, b[2] * sx, b[3] * sy]]], dtype=np.float32)
                else:
                    dec_feed[name] = np.zeros((1, 0, 4), dtype=np.float32)
        dec_outs = decoder.run(None, dec_feed)
        dec_out_names = [o.name for o in decoder.get_outputs()]
        dec_map = dict(zip(dec_out_names, dec_outs))

        masks_raw = dec_map.get("pred_masks")
        if masks_raw is None:
            masks_raw = next((v for k, v in dec_map.items() if "mask" in k.lower()), dec_outs[0])
        ious_raw = dec_map.get("iou_scores")
        if ious_raw is None:
            ious_raw = next((v for k, v in dec_map.items() if "iou" in k.lower()), None)

        masks = np.asarray(masks_raw)
        ious = np.asarray(ious_raw).reshape(-1) if ious_raw is not None else np.array([0.8], dtype=np.float32)
        best_idx = int(np.argmax(ious))
        while masks.ndim > 3:
            masks = masks[0]
        best_mask = masks[min(best_idx, masks.shape[0] - 1)]
        return best_mask, float(np.clip(ious[best_idx], 0.0, 1.0))

    def predict_image(
        self,
        manifest: ModelManifest,
        bundle: LoadedModelBundle,
        image_bgr: np.ndarray,
        *,
        threshold: float,
        candidate_labels: list[str] | None = None,
        prompt: dict[str, Any] | None = None,
    ) -> list[PredictionItem]:
        img_h, img_w = image_bgr.shape[:2]
        active_prompt = prompt or {}
        if "encoder" in bundle.sessions and "decoder" in bundle.sessions:
            variant = str(manifest.preprocessing.extra.get("sam_variant", "mobilesam"))
            if variant == "sam21":
                mask, score = self._run_sam21(manifest, bundle, image_bgr, active_prompt)
            else:
                mask, score = self._run_mobilesam(manifest, bundle, image_bgr, active_prompt)
        elif "model" in bundle.sessions:
            session = bundle.sessions["model"]
            tensor = _prepare_nchw_image(image_bgr, manifest, (256, 256))
            out = np.asarray(session.run(None, {session.get_inputs()[0].name: tensor})[0])
            mask = np.squeeze(out)
            score = 0.85
        else:
            raise ValueError("Segmentation bundle is missing encoder/decoder or model session.")

        if score < threshold:
            return []
        epsilon = float(manifest.postprocessing.extra.get("simplify_epsilon", 2.0))
        converted = mask_to_polygon(mask, img_w, img_h, epsilon=epsilon)
        if converted is None:
            return []
        points, (x, y, w, h) = converted
        label = (candidate_labels[0] if candidate_labels else None) or (manifest.classes[0] if manifest.classes else "object")
        return [
            PredictionItem(
                task_type="polygon_segmentation",
                label=label,
                confidence=round(min(1.0, max(0.0, score)), 4),
                payload={"x": x, "y": y, "width": w, "height": h, "points": points},
                model_id=manifest.id,
                model_version=manifest.version,
            )
        ]

    def validate_and_test(self, manifest: ModelManifest, bundle: LoadedModelBundle) -> AdapterValidationResult:
        inputs, outputs = inspect_sessions(bundle.sessions)
        has_pair = "encoder" in bundle.sessions and "decoder" in bundle.sessions
        has_single = "model" in bundle.sessions
        if not (has_pair or has_single):
            return AdapterValidationResult(
                valid=False,
                inputs=inputs,
                outputs=outputs,
                provider=bundle.provider,
                error_code="incompatible_model_io",
                error_detail="SAM segmentation adapter requires encoder+decoder sessions or a single mask model session.",
            )
        dummy = np.zeros((128, 128, 3), dtype=np.uint8)
        dummy[32:96, 32:96] = 255
        start = time.perf_counter()
        try:
            preds = self.predict_image(manifest, bundle, dummy, threshold=0.0, prompt={"points": [[64, 64]], "point_labels": [1]})
        except Exception as exc:
            return AdapterValidationResult(
                valid=False,
                inputs=inputs,
                outputs=outputs,
                provider=bundle.provider,
                error_code="test_inference_failed",
                error_detail=str(exc)[:240],
            )
        elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
        return AdapterValidationResult(
            valid=True,
            inputs=inputs,
            outputs=outputs,
            provider=bundle.provider,
            latency_ms=elapsed_ms,
            sample_count=len(preds),
        )

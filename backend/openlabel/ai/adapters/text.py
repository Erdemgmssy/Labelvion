import time
from typing import Any
import unicodedata

import numpy as np

from openlabel.ai.adapters.base import (
    AdapterValidationResult,
    ModelAdapter,
    PredictionItem,
    inspect_sessions,
    resolve_id2label,
    softmax,
)
from openlabel.ai.manifest import ModelManifest
from openlabel.ai.runtime import LoadedModelBundle


SPECIAL_TOKENS = frozenset({
    "[CLS]", "[SEP]", "[PAD]", "[MASK]", "[UNK]",
    "<s>", "</s>", "<pad>", "<unk>", "<mask>",
})


def _encode_text(tokenizer: Any, text: str, pair: str | None = None) -> Any:
    if pair is None:
        return tokenizer.encode(text)
    try:
        return tokenizer.encode((text, pair))
    except TypeError:
        return tokenizer.encode(text, pair)


def _extract_tokens(tokenizer: Any, encoding: Any, limit: int) -> list[str]:
    if hasattr(encoding, "tokens"):
        return list(encoding.tokens[:limit])
    ids = list(encoding.ids[:limit])
    if hasattr(tokenizer, "id_to_token"):
        return [tokenizer.id_to_token(int(tid)) or "" for tid in ids]
    return ["" for _ in ids]


def _strip_accents(value: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFD", value) if unicodedata.category(ch) != "Mn")


def align_tokens_to_text(text: str, tokens: list[str]) -> list[tuple[int, int]]:
    """Map WordPiece/SentencePiece/BPE/WordLevel tokens to 0-based Unicode code-point [start, end) spans."""
    offsets: list[tuple[int, int]] = []
    cursor = 0
    text_len = len(text)

    for raw in tokens:
        if not raw or raw in SPECIAL_TOKENS:
            offsets.append((0, 0))
            continue
        piece = raw
        if piece.startswith("##"):
            piece = piece[2:]
        elif piece.startswith("▁"):
            piece = piece[1:]
        elif piece.startswith("Ġ"):
            piece = piece[1:]
        if not piece:
            offsets.append((0, 0))
            continue

        # Direct forward search from cursor
        idx = text.find(piece, cursor)
        if idx != -1 and idx - cursor <= 64:
            end = idx + len(piece)
            offsets.append((idx, end))
            cursor = end
            continue

        # Case-insensitive / accent-normalized fallback (handles uncased or NFD-normalized tokenizers)
        window_end = min(text_len, cursor + max(64, len(piece) * 4))
        matched = False
        piece_norm = _strip_accents(piece).casefold()
        for start_pos in range(cursor, window_end):
            # Grow candidate slice until stripped length matches piece_norm
            if text[start_pos].isspace() and not piece[0].isspace():
                continue
            acc = ""
            end_pos = start_pos
            while end_pos < text_len and len(acc) < len(piece_norm):
                ch = text[end_pos]
                end_pos += 1
                stripped = _strip_accents(ch).casefold()
                acc += stripped
                # Consume any trailing combining marks belonging to this base character
                while end_pos < text_len and unicodedata.category(text[end_pos]) == "Mn":
                    end_pos += 1
            if acc == piece_norm and end_pos > start_pos:
                offsets.append((start_pos, end_pos))
                cursor = end_pos
                matched = True
                break
        if not matched:
            offsets.append((0, 0))
    return offsets


def _encoding_offsets(tokenizer: Any, encoding: Any, text: str, limit: int) -> list[tuple[int, int]]:
    if hasattr(encoding, "offsets"):
        return list(encoding.offsets[:limit])
    tokens = _extract_tokens(tokenizer, encoding, limit)
    return align_tokens_to_text(text, tokens)


def _build_text_feed(session: Any, encoding: Any, max_length: int) -> dict[str, np.ndarray]:
    ids = list(encoding.ids[:max_length])
    mask = list(encoding.attention_mask[:max_length])
    type_ids = list(encoding.type_ids[:max_length]) if hasattr(encoding, "type_ids") else [0] * len(ids)
    feed: dict[str, np.ndarray] = {}
    for meta in session.get_inputs():
        name = meta.name
        if "token_type" in name:
            feed[name] = np.array([type_ids], dtype=np.int64)
        elif "mask" in name:
            feed[name] = np.array([mask], dtype=np.int64)
        else:
            feed[name] = np.array([ids], dtype=np.int64)
    return feed


class ZeroShotNliAdapter(ModelAdapter):
    adapter_id = "zero_shot_nli"
    display_name = "Zero-Shot NLI Text Classification (Multilingual MiniLM / XLM-RoBERTa)"
    supported_tasks = frozenset({"text_classification", "sentiment_analysis"})
    requires_tokenizer = True

    def _resolve_nli_indices(self, manifest: ModelManifest, config: dict[str, Any]) -> tuple[int, int]:
        entail = int(manifest.postprocessing.extra.get("entailment_index", 0))
        contra = int(manifest.postprocessing.extra.get("contradiction_index", 2))
        label2id = config.get("label2id")
        if isinstance(label2id, dict):
            lowered = {str(k).lower(): int(v) for k, v in label2id.items() if isinstance(v, int)}
            if "entailment" in lowered:
                entail = lowered["entailment"]
            if "contradiction" in lowered:
                contra = lowered["contradiction"]
        return entail, contra

    def predict_text(
        self,
        manifest: ModelManifest,
        bundle: LoadedModelBundle,
        text: str,
        *,
        threshold: float,
        candidate_labels: list[str] | None = None,
    ) -> list[PredictionItem]:
        if bundle.tokenizer is None:
            raise ValueError("tokenizer_missing")
        labels = [item.strip() for item in (candidate_labels or []) if item and item.strip()]
        if not labels:
            labels = ["Positive", "Negative", "Neutral"] if manifest.task_type == "sentiment_analysis" else ["general"]

        session = bundle.sessions["model"]
        max_len = manifest.preprocessing.max_length
        template = manifest.postprocessing.hypothesis_template or "This text is about {}."
        entail_idx, contra_idx = self._resolve_nli_indices(manifest, bundle.config)

        raw_scores: list[tuple[str, float]] = []
        for label in labels:
            hypothesis = template.format(label)
            encoding = _encode_text(bundle.tokenizer, text, hypothesis)
            feed = _build_text_feed(session, encoding, max_len)
            logits = np.asarray(session.run(None, feed)[0])
            if logits.ndim > 1:
                logits = logits[0]
            if logits.size > max(entail_idx, contra_idx):
                pair = np.array([logits[contra_idx], logits[entail_idx]], dtype=np.float32)
                entail_prob = float(softmax(pair)[1])
            else:
                entail_prob = float(softmax(logits.astype(np.float32))[0])
            raw_scores.append((label, entail_prob))

        total = sum(score for _, score in raw_scores) or 1.0
        normalized = sorted(
            ((label, score / total if len(raw_scores) > 1 else score) for label, score in raw_scores),
            key=lambda item: item[1],
            reverse=True,
        )
        top_k = max(1, min(manifest.postprocessing.top_k, len(normalized)))
        results: list[PredictionItem] = []
        for label, score in normalized[:top_k]:
            if score < threshold:
                continue
            results.append(
                PredictionItem(
                    task_type=manifest.task_type,
                    label=label,
                    confidence=round(min(1.0, max(0.0, score)), 4),
                    payload={"mode": "zero_shot_nli"},
                    model_id=manifest.id,
                    model_version=manifest.version,
                )
            )
        return results

    def validate_and_test(self, manifest: ModelManifest, bundle: LoadedModelBundle) -> AdapterValidationResult:
        inputs, outputs = inspect_sessions(bundle.sessions)
        if "model" not in bundle.sessions or bundle.tokenizer is None:
            return AdapterValidationResult(
                valid=False,
                inputs=inputs,
                outputs=outputs,
                provider=bundle.provider,
                error_code="tokenizer_required",
                error_detail="Zero-shot NLI adapter requires an ONNX model session and tokenizer.json.",
            )
        start = time.perf_counter()
        try:
            preds = self.predict_text(
                manifest,
                bundle,
                "OpenLabel is a local annotation tool.",
                threshold=0.0,
                candidate_labels=["Technology", "Sports"],
            )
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


class SequenceClassifierAdapter(ModelAdapter):
    adapter_id = "sequence_classifier"
    display_name = "Sequence Text / Sentiment Classifier (ONNX)"
    supported_tasks = frozenset({"text_classification", "sentiment_analysis"})
    requires_tokenizer = True

    def predict_text(
        self,
        manifest: ModelManifest,
        bundle: LoadedModelBundle,
        text: str,
        *,
        threshold: float,
        candidate_labels: list[str] | None = None,
    ) -> list[PredictionItem]:
        if bundle.tokenizer is None:
            raise ValueError("tokenizer_missing")
        session = bundle.sessions["model"]
        encoding = _encode_text(bundle.tokenizer, text)
        feed = _build_text_feed(session, encoding, manifest.preprocessing.max_length)
        logits = np.asarray(session.run(None, feed)[0])
        if logits.ndim > 1:
            logits = logits[0]
        probs = softmax(logits.astype(np.float32))
        id2label = resolve_id2label(manifest, bundle.config)

        aggregated: dict[str, float] = {}
        label_map = manifest.postprocessing.label_map
        for idx, prob in enumerate(probs):
            raw_label = id2label.get(idx, f"class_{idx}")
            mapped = label_map.get(raw_label, raw_label)
            aggregated[mapped] = aggregated.get(mapped, 0.0) + float(prob)

        ranked = sorted(aggregated.items(), key=lambda item: item[1], reverse=True)
        top_k = max(1, min(manifest.postprocessing.top_k, len(ranked)))
        results: list[PredictionItem] = []
        for label, score in ranked[:top_k]:
            if score < threshold:
                continue
            results.append(
                PredictionItem(
                    task_type=manifest.task_type,
                    label=label,
                    confidence=round(min(1.0, max(0.0, score)), 4),
                    payload={"mode": "fixed_sequence_classifier"},
                    model_id=manifest.id,
                    model_version=manifest.version,
                )
            )
        return results

    def validate_and_test(self, manifest: ModelManifest, bundle: LoadedModelBundle) -> AdapterValidationResult:
        inputs, outputs = inspect_sessions(bundle.sessions)
        if "model" not in bundle.sessions or bundle.tokenizer is None:
            return AdapterValidationResult(
                valid=False,
                inputs=inputs,
                outputs=outputs,
                provider=bundle.provider,
                error_code="tokenizer_required",
                error_detail="Sequence classifier adapter requires an ONNX model session and tokenizer.json.",
            )
        start = time.perf_counter()
        try:
            preds = self.predict_text(manifest, bundle, "Great local software!", threshold=0.0)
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


def decode_bio_spans(
    text: str,
    offsets: list[tuple[int, int]],
    tag_ids: list[int],
    tag_scores: list[float],
    id2label: dict[int, str],
    threshold: float,
) -> list[tuple[str, int, int, float]]:
    """Decode BIO tags into canonical 0-based Unicode code-point [start, end) spans."""
    text_len = len(text)
    entities: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None

    def flush() -> None:
        nonlocal current
        if current is None:
            return
        start = max(0, min(text_len, int(current["start"])))
        end = max(0, min(text_len, int(current["end"])))
        while start < end and text[start].isspace():
            start += 1
        while end > start and text[end - 1].isspace():
            end -= 1
        avg_score = sum(current["scores"]) / max(1, len(current["scores"]))
        if end > start and avg_score >= threshold:
            entities.append({"label": current["label"], "start": start, "end": end, "score": avg_score})
        current = None

    for (start, end), tag_id, score in zip(offsets, tag_ids, tag_scores):
        if end <= start or start < 0 or end > text_len:
            flush()
            continue
        raw_tag = id2label.get(int(tag_id), "O")
        if raw_tag == "O" or not raw_tag:
            flush()
            continue
        if "-" in raw_tag:
            prefix, entity_type = raw_tag.split("-", 1)
        else:
            prefix, entity_type = "B", raw_tag

        if prefix == "B":
            if current is not None and current["label"] == entity_type and start == current["end"]:
                current["end"] = end
                current["scores"].append(float(score))
            else:
                flush()
                current = {"label": entity_type, "start": start, "end": end, "scores": [float(score)]}
        elif prefix == "I":
            if current is not None and current["label"] == entity_type:
                current["end"] = end
                current["scores"].append(float(score))
            else:
                flush()
                current = {"label": entity_type, "start": start, "end": end, "scores": [float(score)]}
        else:
            flush()
    flush()
    return [(e["label"], e["start"], e["end"], float(e["score"])) for e in entities]


class TokenNerAdapter(ModelAdapter):
    adapter_id = "token_ner"
    display_name = "Token Classification / NER (ONNX)"
    supported_tasks = frozenset({"span_annotation"})
    requires_tokenizer = True

    def predict_text(
        self,
        manifest: ModelManifest,
        bundle: LoadedModelBundle,
        text: str,
        *,
        threshold: float,
        candidate_labels: list[str] | None = None,
    ) -> list[PredictionItem]:
        if bundle.tokenizer is None:
            raise ValueError("tokenizer_missing")
        session = bundle.sessions["model"]
        max_len = manifest.preprocessing.max_length
        encoding = _encode_text(bundle.tokenizer, text)
        feed = _build_text_feed(session, encoding, max_len)
        logits = np.asarray(session.run(None, feed)[0])
        if logits.ndim == 3:
            logits = logits[0]
        probs = softmax(logits.astype(np.float32), axis=-1)
        tag_ids = np.argmax(probs, axis=-1).tolist()
        tag_scores = np.max(probs, axis=-1).tolist()
        offsets = _encoding_offsets(bundle.tokenizer, encoding, text, len(tag_ids))
        id2label = resolve_id2label(manifest, bundle.config)
        decoded = decode_bio_spans(text, offsets, tag_ids, tag_scores, id2label, threshold)
        label_map = manifest.postprocessing.label_map
        results: list[PredictionItem] = []
        for entity_label, start, end, score in decoded:
            mapped = label_map.get(entity_label, entity_label)
            results.append(
                PredictionItem(
                    task_type="span_annotation",
                    label=mapped,
                    confidence=round(min(1.0, max(0.0, score)), 4),
                    payload={"start": start, "end": end, "text": text[start:end]},
                    model_id=manifest.id,
                    model_version=manifest.version,
                )
            )
        return results

    def validate_and_test(self, manifest: ModelManifest, bundle: LoadedModelBundle) -> AdapterValidationResult:
        inputs, outputs = inspect_sessions(bundle.sessions)
        if "model" not in bundle.sessions or bundle.tokenizer is None:
            return AdapterValidationResult(
                valid=False,
                inputs=inputs,
                outputs=outputs,
                provider=bundle.provider,
                error_code="tokenizer_required",
                error_detail="Token NER adapter requires an ONNX model session and tokenizer.json.",
            )
        start = time.perf_counter()
        try:
            preds = self.predict_text(manifest, bundle, "Ayşe İstanbul'da çalışıyor 🚀", threshold=0.0)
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

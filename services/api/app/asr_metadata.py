"""Versioned capture and validation for local Faster Whisper evidence.

Decoder scores are preserved as raw evidence. They are not calibrated
probabilities that a transcript is correct and are not consumed by ranking.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import math
from importlib import metadata as package_metadata
from pathlib import Path
from typing import Any

ASR_METADATA_SCHEMA_VERSION = 1
TRANSCRIPT_TIMESTAMP_DOMAIN = "transcription_audio_relative_seconds"
_SEGMENT_SIGNALS = {
    "avg_logprob": (None, 0.0),
    "no_speech_prob": (0.0, 1.0),
    "compression_ratio": (0.0, None),
    "temperature": (0.0, 1.0),
}
_MISSING = object()


class ASRMetadataError(ValueError):
    """Raised when decoder metadata cannot be represented safely."""


def _number(value: object, name: str, *, minimum: float | None = None,
            maximum: float | None = None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ASRMetadataError(f"{name} must be a real number.")
    result = float(value)
    if not math.isfinite(result):
        raise ASRMetadataError(f"{name} must be finite.")
    if minimum is not None and result < minimum:
        raise ASRMetadataError(f"{name} is below its supported range.")
    if maximum is not None and result > maximum:
        raise ASRMetadataError(f"{name} is above its supported range.")
    return result


def _interval(raw: object, name: str) -> dict[str, float]:
    start = _number(getattr(raw, "start", _MISSING), f"{name}.start", minimum=0)
    end = _number(getattr(raw, "end", _MISSING), f"{name}.end", minimum=0)
    if end < start:
        raise ASRMetadataError(f"{name} end precedes its start.")
    return {"start_seconds": start, "end_seconds": end}


def _optional_signal(raw: object, name: str) -> object:
    value = getattr(raw, name, _MISSING)
    if value is _MISSING:
        return _MISSING
    if value is None:
        return None
    low, high = _SEGMENT_SIGNALS[name]
    return _number(value, name, minimum=low, maximum=high)


def _json_value(value: Any, depth: int = 0) -> Any:
    """Convert inspectable decoder defaults to bounded JSON data."""
    if depth > 16:
        raise ASRMetadataError("A decode parameter exceeds the nesting limit.")
    if value is None or isinstance(value, (str, bool, int)):
        if isinstance(value, str) and len(value) > 4096:
            raise ASRMetadataError("A decode parameter string exceeds its limit.")
        return value
    if isinstance(value, float):
        return _number(value, "decode parameter")
    if isinstance(value, (list, tuple)):
        if len(value) > 256:
            raise ASRMetadataError("A decode parameter list exceeds its limit.")
        return [_json_value(item, depth + 1) for item in value]
    if isinstance(value, dict):
        if len(value) > 256:
            raise ASRMetadataError("A decode parameter object exceeds its limit.")
        return {str(key): _json_value(item, depth + 1) for key, item in value.items()}
    raise ASRMetadataError("A decode parameter is not JSON-compatible.")


def effective_decode_parameters(transcribe_method: Any, explicit: dict[str, Any]) -> dict[str, Any]:
    """Capture effective method defaults without changing the inference call."""
    try:
        signature = inspect.signature(transcribe_method)
        bound = signature.bind_partial(object(), **explicit)
        bound.apply_defaults()
        values = {key: value for key, value in bound.arguments.items() if key != "audio"}
        return _json_value(values)
    except (TypeError, ValueError, ASRMetadataError):
        # Some test doubles and third-party wrappers do not expose signatures.
        # Preserve the exact arguments the application supplied in that case.
        return _json_value(explicit)


def _model_state_digest(model_path: Path) -> str | None:
    """Fingerprint the small file-state manifest, not the (possibly huge) weights."""
    names = ("model.bin", "config.json", "tokenizer.json", "preprocessor_config.json")
    state: list[dict[str, Any]] = []
    try:
        for name in names:
            path = model_path / name
            if path.is_file():
                stat = path.stat()
                state.append({"name": name, "size_bytes": stat.st_size, "mtime_ns": stat.st_mtime_ns})
    except OSError:
        return None
    if not state:
        return None
    canonical = json.dumps(state, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _runtime_version() -> str | None:
    try:
        return package_metadata.version("faster-whisper")
    except package_metadata.PackageNotFoundError:
        return None


def capture_segment_metadata(segment: Any, text: str, words: list[Any], index: int) -> dict[str, Any]:
    timing = _interval(segment, f"segment[{index}]")
    signals: dict[str, float | None] = {}
    for name in _SEGMENT_SIGNALS:
        value = _optional_signal(segment, name)
        if value is not _MISSING:
            signals[name] = value

    word_evidence: list[dict[str, Any]] = []
    for word_index, word in enumerate(words):
        word_timing = _interval(word, f"segment[{index}].word[{word_index}]")
        item: dict[str, Any] = {
            "index": word_index,
            "raw_timing": word_timing,
        }
        probability = getattr(word, "probability", _MISSING)
        if probability is not _MISSING:
            item["probability"] = None if probability is None else _number(
                probability, "word.probability", minimum=0.0, maximum=1.0
            )
        word_evidence.append(item)

    return {
        "schema_version": ASR_METADATA_SCHEMA_VERSION,
        "source_text_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "timestamp_domain": TRANSCRIPT_TIMESTAMP_DOMAIN,
        "raw_timing": timing,
        "signals": signals,
        "word_evidence": word_evidence,
    }


def capture_transcription_metadata(
    *, model_name: str, model_path: Path, transcribe_method: Any,
    explicit_parameters: dict[str, Any], info: Any,
    model_load_parameters: dict[str, Any] | None = None,
) -> dict[str, Any]:
    language = getattr(info, "language", _MISSING)
    language_probability = getattr(info, "language_probability", _MISSING)
    provenance: dict[str, Any] = {
        "schema_version": ASR_METADATA_SCHEMA_VERSION,
        "provider": "faster-whisper",
        "provider_version": _runtime_version(),
        "model": {
            "identifier": model_name,
            "version": None,
            "revision": None,
            "asset_state_sha256": _model_state_digest(model_path),
        },
        "model_load_parameters": _json_value(model_load_parameters or {}),
        "decode_parameters": effective_decode_parameters(transcribe_method, explicit_parameters),
        "timestamp_domain": TRANSCRIPT_TIMESTAMP_DOMAIN,
    }
    if language is not _MISSING:
        if language is not None and not isinstance(language, str):
            raise ASRMetadataError("language must be text or null.")
        provenance["language"] = language
    if language_probability is not _MISSING:
        provenance["language_probability"] = (
            None if language_probability is None else _number(
                language_probability, "language_probability", minimum=0.0, maximum=1.0
            )
        )
    return provenance


def validate_asr_metadata(value: object) -> dict[str, Any]:
    """Validate the version-1 persisted envelope and return JSON-safe data."""
    if (not isinstance(value, dict) or isinstance(value.get("schema_version"), bool)
            or value.get("schema_version") != ASR_METADATA_SCHEMA_VERSION):
        raise ASRMetadataError("Unsupported ASR metadata schema.")
    provider = value.get("provider")
    if provider != "faster-whisper":
        raise ASRMetadataError("Unsupported ASR provider.")
    version = value.get("provider_version")
    if version is not None and not isinstance(version, str):
        raise ASRMetadataError("provider_version must be text or null.")
    model = value.get("model")
    if not isinstance(model, dict) or not isinstance(model.get("identifier"), str) or not model["identifier"] or len(model["identifier"]) > 200:
        raise ASRMetadataError("model identifier is required.")
    for key in ("version", "revision"):
        if model.get(key) is not None and not isinstance(model[key], str):
            raise ASRMetadataError(f"model.{key} must be text or null.")
    digest = model.get("asset_state_sha256")
    if digest is not None and (not isinstance(digest, str) or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest)):
        raise ASRMetadataError("model asset state digest is invalid.")
    if value.get("timestamp_domain") != TRANSCRIPT_TIMESTAMP_DOMAIN:
        raise ASRMetadataError("ASR timestamp domain is invalid.")
    params = value.get("decode_parameters")
    if not isinstance(params, dict):
        raise ASRMetadataError("decode_parameters must be an object.")
    safe_params = _json_value(params)
    load_params = value.get("model_load_parameters")
    if not isinstance(load_params, dict):
        raise ASRMetadataError("model_load_parameters must be an object.")
    safe_load_params = _json_value(load_params)
    if "language" in value and value["language"] is not None and not isinstance(value["language"], str):
        raise ASRMetadataError("language must be text or null.")
    if "language_probability" in value and value["language_probability"] is not None:
        _number(value["language_probability"], "language_probability", minimum=0.0, maximum=1.0)
    segments = value.get("segments")
    if not isinstance(segments, list) or len(segments) > 5000:
        raise ASRMetadataError("segments must be an array.")
    checked_segments = []
    for i, item in enumerate(segments):
        if (not isinstance(item, dict) or isinstance(item.get("schema_version"), bool)
                or item.get("schema_version") != ASR_METADATA_SCHEMA_VERSION):
            raise ASRMetadataError(f"segments[{i}] has an invalid schema version.")
        source_digest = item.get("source_text_sha256")
        if not isinstance(source_digest, str) or len(source_digest) != 64 or any(c not in "0123456789abcdef" for c in source_digest):
            raise ASRMetadataError(f"segments[{i}] source text digest is invalid.")
        if item.get("timestamp_domain") != TRANSCRIPT_TIMESTAMP_DOMAIN:
            raise ASRMetadataError(f"segments[{i}] timestamp domain is invalid.")
        raw_timing = item.get("raw_timing")
        if not isinstance(raw_timing, dict):
            raise ASRMetadataError(f"segments[{i}] raw timing is required.")
        start = _number(raw_timing.get("start_seconds"), f"segments[{i}].start", minimum=0.0)
        end = _number(raw_timing.get("end_seconds"), f"segments[{i}].end", minimum=0.0)
        if end < start:
            raise ASRMetadataError(f"segments[{i}] end precedes start.")
        signals = item.get("signals")
        if not isinstance(signals, dict) or any(key not in _SEGMENT_SIGNALS for key in signals):
            raise ASRMetadataError(f"segments[{i}] signals are invalid.")
        checked_signals = {}
        for key, raw in signals.items():
            checked_signals[key] = None if raw is None else _number(
                raw, f"segments[{i}].{key}", minimum=_SEGMENT_SIGNALS[key][0], maximum=_SEGMENT_SIGNALS[key][1]
            )
        evidence = item.get("word_evidence")
        if not isinstance(evidence, list) or len(evidence) > 1000:
            raise ASRMetadataError(f"segments[{i}] word_evidence must be an array.")
        checked_words = []
        seen_indices: set[int] = set()
        for j, word in enumerate(evidence):
            if not isinstance(word, dict) or isinstance(word.get("index"), bool) or not isinstance(word.get("index"), int) or word["index"] < 0 or word["index"] in seen_indices:
                raise ASRMetadataError(f"segments[{i}].word_evidence[{j}] index is invalid.")
            seen_indices.add(word["index"])
            word_raw_timing = word.get("raw_timing")
            if not isinstance(word_raw_timing, dict):
                raise ASRMetadataError(f"segments[{i}].word_evidence[{j}] timing is invalid.")
            ws = _number(word_raw_timing.get("start_seconds"), "word.start", minimum=0.0)
            we = _number(word_raw_timing.get("end_seconds"), "word.end", minimum=0.0)
            if we < ws:
                raise ASRMetadataError("word end precedes start.")
            checked_word = {"index": word["index"],
                            "raw_timing": {"start_seconds": ws, "end_seconds": we}}
            if "probability" in word:
                raw_probability = word["probability"]
                checked_word["probability"] = None if raw_probability is None else _number(
                    raw_probability, "word.probability", minimum=0.0, maximum=1.0
                )
            checked_words.append(checked_word)
        if seen_indices != set(range(len(evidence))):
            raise ASRMetadataError(f"segments[{i}] word evidence indices are not contiguous.")
        checked_item = {
            "schema_version": ASR_METADATA_SCHEMA_VERSION,
            "source_text_sha256": source_digest,
            "timestamp_domain": TRANSCRIPT_TIMESTAMP_DOMAIN,
            "raw_timing": {"start_seconds": start, "end_seconds": end},
            "signals": checked_signals,
            "word_evidence": checked_words,
        }
        source_words = item.get("source_words")
        if source_words is not None:
            if not isinstance(source_words, list):
                raise ASRMetadataError(f"segments[{i}] source_words must be an array.")
            copied_words = []
            for word in source_words:
                if not isinstance(word, dict) or not isinstance(word.get("text"), str):
                    raise ASRMetadataError(f"segments[{i}] source word is invalid.")
                ws = _number(word.get("start"), "source_word.start", minimum=0.0)
                we = _number(word.get("end"), "source_word.end", minimum=0.0)
                if we < ws:
                    raise ASRMetadataError("source word end precedes start.")
                copied_words.append({"start": ws, "end": we, "text": word["text"]})
            checked_item["source_words"] = copied_words
            if len(copied_words) != len(checked_words):
                raise ASRMetadataError(f"segments[{i}] source word count does not match its evidence.")
        checked_segments.append(checked_item)
    result = {
        "schema_version": ASR_METADATA_SCHEMA_VERSION,
        "provider": "faster-whisper",
        "provider_version": version,
        "model": {"identifier": model["identifier"], "version": model.get("version"),
                  "revision": model.get("revision"), "asset_state_sha256": digest},
        "model_load_parameters": safe_load_params,
        "decode_parameters": safe_params,
        "timestamp_domain": TRANSCRIPT_TIMESTAMP_DOMAIN,
        "segments": checked_segments,
    }
    for key in ("language", "language_probability"):
        if key in value:
            result[key] = value[key] if value[key] is None or key == "language" else _number(
                value[key], key, minimum=0.0, maximum=1.0
            )
    return result

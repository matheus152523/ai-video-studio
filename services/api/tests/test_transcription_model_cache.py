from __future__ import annotations

import time
from pathlib import Path

import pytest

from app import transcription


def _model_dir(root: Path, name: str = "model") -> Path:
    path = root / name
    path.mkdir()
    (path / "model.bin").write_bytes(b"weights")
    (path / "config.json").write_text("{}", encoding="utf-8")
    (path / "tokenizer.json").write_text("{}", encoding="utf-8")
    return path


def test_local_model_cache_reuses_unchanged_model(tmp_path: Path) -> None:
    transcription.clear_whisper_model_cache()
    calls: list[tuple[object, dict[str, object]]] = []

    def factory(path: object, **kwargs: object) -> object:
        model = object()
        calls.append((path, kwargs))
        return model

    try:
        model_dir = _model_dir(tmp_path)
        first = transcription._get_cached_whisper_model(model_dir, factory)
        second = transcription._get_cached_whisper_model(model_dir, factory)

        assert first is second
        assert len(calls) == 1
        assert calls[0][1] == {
            "device": "cpu",
            "compute_type": "int8",
            "cpu_threads": calls[0][1]["cpu_threads"],
            "num_workers": 1,
            "local_files_only": True,
        }
        assert 1 <= calls[0][1]["cpu_threads"] <= 8
    finally:
        transcription.clear_whisper_model_cache()


def test_local_model_cache_invalidates_changed_weights(tmp_path: Path) -> None:
    transcription.clear_whisper_model_cache()
    calls: list[object] = []

    def factory(path: object, **kwargs: object) -> object:
        model = object()
        calls.append(model)
        return model

    try:
        model_dir = _model_dir(tmp_path)
        first = transcription._get_cached_whisper_model(model_dir, factory)
        (model_dir / "model.bin").write_bytes(b"changed weights")
        second = transcription._get_cached_whisper_model(model_dir, factory)

        assert first is not second
        assert len(calls) == 2
    finally:
        transcription.clear_whisper_model_cache()


def test_local_model_cache_idle_expiry_is_bounded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    transcription.clear_whisper_model_cache()
    monkeypatch.setattr(transcription, "WHISPER_MODEL_IDLE_TTL_SECONDS", 0.15)

    try:
        model_dir = _model_dir(tmp_path)
        model = transcription._get_cached_whisper_model(model_dir, lambda *args, **kwargs: object())
        transcription._schedule_whisper_model_expiry(model)

        timer = transcription._WHISPER_MODEL_CACHE_TIMER
        assert timer is not None
        assert timer.daemon is True

        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and transcription._WHISPER_MODEL_CACHE is not None:
            time.sleep(0.01)

        assert transcription._WHISPER_MODEL_CACHE is None
        assert transcription._WHISPER_MODEL_CACHE_KEY is None
    finally:
        transcription.clear_whisper_model_cache()


def test_load_pcm16_mono_wav_decodes_without_pyav(tmp_path: Path) -> None:
    import wave

    np = pytest.importorskip("numpy")
    wav_path = tmp_path / "sample.wav"
    with wave.open(str(wav_path), "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(16000)
        wav_file.writeframes((np.array([0, 16384, -16384], dtype="<i2")).tobytes())

    loaded = transcription._load_pcm16_mono_wav(wav_path)
    assert isinstance(loaded, np.ndarray)
    assert loaded.dtype == np.float32
    assert loaded.tolist() == pytest.approx([0.0, 0.5, -0.5], abs=1e-6)


def test_load_pcm16_mono_wav_rejects_corrupt_empty_and_wrong_format_files(
    tmp_path: Path,
) -> None:
    import wave

    corrupt_wav = tmp_path / "corrupt.wav"
    corrupt_wav.write_bytes(b"not a valid riff wav")
    with pytest.raises(transcription.LocalTranscriptionError, match="invalid or unreadable"):
        transcription._load_pcm16_mono_wav(corrupt_wav)

    wrong_rate_wav = tmp_path / "wrong-rate.wav"
    with wave.open(str(wrong_rate_wav), "wb") as wav_file:
        wav_file.setnchannels(2)
        wav_file.setsampwidth(2)
        wav_file.setframerate(44100)
        wav_file.writeframes(b"\x00\x00" * 4)
    with pytest.raises(transcription.LocalTranscriptionError, match="unexpected temporary WAV format"):
        transcription._load_pcm16_mono_wav(wrong_rate_wav)

    empty_wav = tmp_path / "empty.wav"
    with wave.open(str(empty_wav), "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(16000)
        wav_file.writeframes(b"")
    with pytest.raises(transcription.LocalTranscriptionError, match="empty or truncated"):
        transcription._load_pcm16_mono_wav(empty_wav)


def test_load_pcm16_mono_wav_falls_back_to_path_only_when_valid_wav_and_numpy_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import builtins
    import wave

    valid_wav = tmp_path / "valid.wav"
    with wave.open(str(valid_wav), "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(16000)
        wav_file.writeframes(b"\x00\x00" * 16)

    corrupt_wav = tmp_path / "stub.wav"
    corrupt_wav.write_bytes(b"wav")

    real_import = builtins.__import__

    def import_without_numpy(name: str, *args: object, **kwargs: object) -> object:
        if name == "numpy":
            raise ImportError("numpy unavailable")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", import_without_numpy)
    assert transcription._load_pcm16_mono_wav(valid_wav) == str(valid_wav)
    with pytest.raises(transcription.LocalTranscriptionError):
        transcription._load_pcm16_mono_wav(corrupt_wav)

# Local transcription

AI Video Studio can transcribe audio from an imported video using faster-whisper on the local CPU. This is an optional capability; importing, previewing, and manually cutting videos do not require it.

## Install and configure

From `services/api`, install the optional dependency:

```powershell
python -m pip install -e ".[transcription]"
```

Set `AI_VIDEO_STUDIO_WHISPER_MODEL` to a local CTranslate2 model directory containing `model.bin`, `config.json`, and `tokenizer.json`:

```powershell
$env:AI_VIDEO_STUDIO_WHISPER_MODEL = "D:\Models\faster-whisper-small"
```

Then restart the API and choose **Transcrever localmente** on an imported video. The service extracts mono 16 kHz audio with FFmpeg, runs faster-whisper in CPU INT8 mode, detects the language, and stores text with segment and word timestamps in the local SQLite database.

The directory and all three files must already exist. AI Video Studio does not download weights or tokenizers and loads the model in local-only mode. faster-whisper accepts local CTranslate2 model directories; its upstream documentation describes model conversion and local loading. See [faster-whisper installation and usage](https://github.com/SYSTRAN/faster-whisper#model-conversion).

## License and data handling

The faster-whisper software repository identifies its code as MIT licensed. Model weights are separate artifacts and can have different terms. Review the license and usage restrictions of every model before obtaining or using it; AI Video Studio does not bundle a model.

Video and audio stay on this device during transcription. The model path and transcript text are not sent to an external service. Do not use a model or media file unless you have the right to use it.

## Task behavior

The API creates a local task and exposes its state at `GET /api/v1/tasks/{task_id}`. Recent task states (up to 100) can be listed at `GET /api/v1/projects/{project_id}/tasks` and are shown in the project view. Completed transcripts can be listed by project and fetched by ID. Progress follows the last processed audio timestamp, so it does not predict remaining runtime. Tasks execute in the API process. Queued tasks can be cancelled immediately. A running task reports that cancellation was requested until the worker reaches a safe stop point; the project task history keeps this state across window reloads. During audio extraction, cancellation waits for FFmpeg to finish or time out. During inference, the worker stops at the next yielded segment. A service restart marks unfinished work as failed; a pending cancellation observed on restart is recorded as cancelled.

## Current limits

- CPU INT8 inference only; GPU selection is not exposed yet.
- No speaker diarization, translation, or automatic correction.
- Transcript segments can be edited in the app; the edited text is used in SRT/VTT downloads. A segment timestamp can fill the manual clip range. Captions are not burned into rendered MP4 files.
- Cancellation is cooperative: audio extraction is not force-killed, and inference may wait until faster-whisper yields its next segment. A service restart marks a pending cancellation as cancelled.
- Actual model quality, memory use, and processing speed depend on the selected model and hardware. The CI test stubs the model and checks task storage; it does not benchmark or validate a real model.

## Review and subtitle export

Edit a segment in the project transcript panel and save it to the local database. SRT and WebVTT downloads use the current saved text and the original segment timestamps. Use **Usar intervalo no corte** to copy a segment's start and end into the manual trim controls, then render that range as MP4.

SRT/VTT are sidecar subtitle files. They are not embedded or burned into the MP4 export. Editing subtitle text does not change audio, segment timing, or the source media.

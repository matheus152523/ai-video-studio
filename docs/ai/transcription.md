# Local transcription

AI Video Studio can transcribe audio from an imported video using faster-whisper on the local CPU. This is an optional capability; importing, previewing, and manually cutting videos do not require it.

## Install and configure

From `services/api`, install the optional dependency:

```powershell
python -m pip install -e ".[transcription]"
```

Set `AI_VIDEO_STUDIO_WHISPER_MODEL` to a local CTranslate2 model directory with `config.json` and `tokenizer.json`:

```powershell
$env:AI_VIDEO_STUDIO_WHISPER_MODEL = "D:\Models\faster-whisper-small"
```

Then restart the API and choose **Transcrever localmente** on an imported video. The service extracts mono 16 kHz audio with FFmpeg, runs faster-whisper in CPU INT8 mode, detects the language, and stores text with segment and word timestamps in the local SQLite database.

The directory must already exist. AI Video Studio does not download weights or tokenizers and loads the model in local-only mode. faster-whisper accepts local CTranslate2 model directories; its upstream documentation describes model conversion and local loading. See [faster-whisper installation and usage](https://github.com/SYSTRAN/faster-whisper#model-conversion).

## License and data handling

The faster-whisper software repository identifies its code as MIT licensed. Model weights are separate artifacts and can have different terms. Review the license and usage restrictions of every model before obtaining or using it; AI Video Studio does not bundle a model.

Video and audio stay on this device during transcription. The model path and transcript text are not sent to an external service. Do not use a model or media file unless you have the right to use it.

## Task behavior

The API creates a local task and exposes its state at `GET /api/v1/tasks/{task_id}`. Completed transcripts can be listed by project and fetched by ID. Progress follows the last processed audio timestamp, so it does not predict remaining runtime. Tasks execute in the API process; a service restart marks unfinished work as failed rather than resuming it.

## Current limits

- CPU INT8 inference only; GPU selection is not exposed yet.
- No speaker diarization, translation, or automatic correction.
- Transcript segments can be reviewed in the app, but text editing and regenerating captions are not implemented yet.
- Actual model quality, memory use, and processing speed depend on the selected model and hardware. The CI test stubs the model and checks task storage; it does not benchmark or validate a real model.

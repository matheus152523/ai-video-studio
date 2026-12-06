# Local API

Python 3.11+. Install FFmpeg with H.264 (libx264) and AAC encoders. Make both `ffmpeg` and `ffprobe` available on PATH, or set `AI_VIDEO_STUDIO_FFMPEG` and `AI_VIDEO_STUDIO_FFPROBE` to executable paths. The application does not download or bundle FFmpeg.

From this directory:

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
uvicorn app.main:app --host 127.0.0.1 --port 8765
```

OpenAPI docs are available at `http://127.0.0.1:8765/docs` while the service is running. The API binds to loopback only. Project metadata, imported videos and rendered cuts are stored under the operating system's local application data directory. Set `AI_VIDEO_STUDIO_DATA_DIR` to override that location.

Local imports accept MP4, MKV, MOV, WebM, M4V, and AVI files up to 5 GiB. `ffprobe` validates the media and extracts duration, dimensions, and codecs. The original filename is metadata only and is never used as a storage path.

A source can be previewed from the project library. Manual exports accept a start and end time within the source duration and are re-encoded to H.264/AAC MP4. A clip is limited to 5 minutes; FFmpeg rendering runs synchronously and has a 15-minute timeout. No source media is modified. Deleting a project removes its imported sources and generated exports.

Run the project lifecycle and synthetic-media checks with `python -m pytest`.


The read-only `GET /api/v1/hardware` endpoint reports the operating system, processor, logical CPU count, memory, and free space on the local data volume. When `nvidia-smi` is available, it also reports detected NVIDIA devices and driver details using a two-second, shell-free probe. The diagnostic runs only when requested, performs no benchmark, and sends no hardware details over the network. CUDA inference support remains unverified; current local transcription is configured for CPU.


The desktop also provides a literal local search over already saved transcript segments through `GET /api/v1/search?q=...`. Queries are limited to 2–120 characters and responses to 250 results (the desktop requests at most 100). Matching is case-insensitive substring matching with timestamps; semantic search and indexed lookup are not implemented yet.

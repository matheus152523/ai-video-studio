# Local API

Python 3.11+. Install FFmpeg separately and make `ffprobe` available on PATH (or set `AI_VIDEO_STUDIO_FFPROBE` to its executable path). The application does not download or bundle FFmpeg.

From this directory:

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
uvicorn app.main:app --host 127.0.0.1 --port 8765
```

OpenAPI docs are available at `http://127.0.0.1:8765/docs` while the service is running. The API binds to loopback only. Project metadata and imported videos are stored under the operating system's local application data directory. Set `AI_VIDEO_STUDIO_DATA_DIR` to override that location.

Local imports accept MP4, MKV, MOV, WebM, M4V, and AVI files up to 5 GiB. `ffprobe` validates the media and extracts duration, dimensions, and codecs. Media is kept under its project directory; deleting a project removes its imported media. The original filename is metadata only and is never used as a storage path.

Run the project and import checks with `python -m pytest`.

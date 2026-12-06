# Local API

Python 3.11+. From this directory:

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
uvicorn app.main:app --host 127.0.0.1 --port 8765
```

OpenAPI docs are available at `http://127.0.0.1:8765/docs` while the service is running. The API binds to loopback only; project data is stored under the operating system's local application data directory. Set `AI_VIDEO_STUDIO_DATA_DIR` to override that location.

Run the requested project lifecycle checks with `python -m pytest`.

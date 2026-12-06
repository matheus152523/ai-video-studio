import sys

import uvicorn

from app.main import app


if __name__ == "__main__":
    if "--verify-transcription-runtime" in sys.argv:
        from faster_whisper import WhisperModel  # noqa: F401

        print("faster-whisper runtime is available.")
        raise SystemExit(0)

    uvicorn.run(
        app,
        host="127.0.0.1",
        port=8765,
        log_level="error",
        access_log=False,
        workers=1,
    )

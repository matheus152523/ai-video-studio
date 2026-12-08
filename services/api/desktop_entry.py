import os
import re
import sys

import uvicorn

from app.main import app


_PACKAGED_TOKEN_PATTERN = re.compile(r"^[0-9a-fA-F]{64}$")


def validate_packaged_api_token(token: str | None) -> str:
    """Require the 256-bit token injected by the packaged Tauri desktop shell."""
    if token is None or _PACKAGED_TOKEN_PATTERN.fullmatch(token) is None:
        raise ValueError("The packaged desktop API token is missing or invalid.")
    return token


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if "--verify-transcription-runtime" in args:
        from faster_whisper import WhisperModel  # noqa: F401

        print("faster-whisper runtime is available.")
        return 0

    try:
        validate_packaged_api_token(os.environ.get("AI_VIDEO_STUDIO_API_TOKEN"))
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    uvicorn.run(app, host="127.0.0.1", port=8765, log_level="error", access_log=False, workers=1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
API_DIR = ROOT / "services" / "api"
DESKTOP_BINARIES = ROOT / "apps" / "desktop" / "src-tauri" / "binaries"


def rust_host() -> str:
    details = subprocess.run(
        ["rustc", "-vV"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    for line in details.splitlines():
        if line.startswith("host: "):
            return line.removeprefix("host: ").strip()
    raise RuntimeError("Could not determine the Rust host target triple.")


def main() -> None:
    target = os.environ.get("TAURI_ENV_TARGET_TRIPLE") or rust_host()
    host = rust_host()
    if target != host:
        raise SystemExit(
            "PyInstaller cannot cross-compile the API sidecar. "
            f"Build on a matching host (requested {target}, current host {host})."
        )

    extension = ".exe" if "windows" in target else ""
    output = DESKTOP_BINARIES / f"ai-video-studio-api-{target}{extension}"
    sources = [Path(__file__).resolve(), API_DIR / "desktop_entry.py", API_DIR / "pyproject.toml"]
    sources.extend((API_DIR / "app").rglob("*.py"))
    latest_source = max(path.stat().st_mtime for path in sources if path.is_file())
    if (
        output.is_file()
        and output.stat().st_mtime >= latest_source
        and os.environ.get("AI_VIDEO_STUDIO_REBUILD_SIDECAR") != "1"
    ):
        print(f"Local API sidecar is up to date: {output.name}")
        return

    build_dir = API_DIR / "build" / "pyinstaller"
    dist_dir = API_DIR / "build" / "dist"
    shutil.rmtree(build_dir, ignore_errors=True)
    shutil.rmtree(dist_dir, ignore_errors=True)

    command = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--name",
        "ai-video-studio-api",
        "--paths",
        str(API_DIR),
        "--workpath",
        str(build_dir),
        "--distpath",
        str(dist_dir),
        "--specpath",
        str(build_dir),
        "--collect-all",
        "fastapi",
        "--collect-all",
        "starlette",
        "--collect-all",
        "uvicorn",
        "--collect-all",
        "python_multipart",
        "--collect-all",
        "faster_whisper",
        "--collect-all",
        "ctranslate2",
        "--collect-all",
        "av",
        "--hidden-import",
        "app.main",
        str(API_DIR / "desktop_entry.py"),
    ]
    subprocess.run(command, cwd=API_DIR, check=True)

    built = dist_dir / f"ai-video-studio-api{extension}"
    if not built.is_file():
        raise RuntimeError("PyInstaller did not produce the expected API sidecar.")
    DESKTOP_BINARIES.mkdir(parents=True, exist_ok=True)
    shutil.copy2(built, output)
    if platform.system() != "Windows":
        output.chmod(0o755)
    print(f"Built local API sidecar: {output}")


if __name__ == "__main__":
    main()

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path, PurePosixPath
from typing import Any

SCHEMA_VERSION = 1
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")


class ManifestError(ValueError):
    pass


def _relative_path(root: Path, relative: str) -> Path:
    if not isinstance(relative, str) or not relative or "\\" in relative:
        raise ManifestError("Manifest paths must be non-empty POSIX relative paths.")
    pure = PurePosixPath(relative)
    if pure.as_posix() != relative:
        raise ManifestError("Manifest paths must use canonical POSIX relative spelling.")
    if pure.is_absolute() or any(part in ("", ".", "..") for part in pure.parts):
        raise ManifestError("Manifest contains an unsafe relative path.")
    candidate = root.joinpath(*pure.parts)
    current = root
    for part in pure.parts:
        current = current / part
        if current.is_symlink():
            raise ManifestError("Symbolic links are not accepted in artifact manifests.")
    if not candidate.resolve(strict=True).is_relative_to(root.resolve()) or not candidate.is_file():
        raise ManifestError("Manifest path is outside the artifact directory or is not a file.")
    return candidate


def _safe_output_path(root: Path, relative: str) -> Path:
    if not isinstance(relative, str) or not relative or "\\" in relative:
        raise ManifestError("Manifest output must be a POSIX relative path.")
    pure = PurePosixPath(relative)
    if pure.as_posix() != relative:
        raise ManifestError("Manifest paths must use canonical POSIX relative spelling.")
    if pure.is_absolute() or any(part in ("", ".", "..") for part in pure.parts):
        raise ManifestError("Manifest output path is unsafe.")
    candidate = root.joinpath(*pure.parts)
    if not candidate.resolve().is_relative_to(root.resolve()):
        raise ManifestError("Manifest output escapes the artifact directory.")
    if candidate.exists() and candidate.is_symlink():
        raise ManifestError("Manifest output may not be a symbolic link.")
    return candidate


def _digest(path: Path) -> str:
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def create_manifest(directory: Path, output: str, files: list[str], provenance: dict[str, str], classification: str = "unsigned-internal") -> dict[str, Any]:
    root = directory.resolve(strict=True)
    if not root.is_dir() or not files or len(set(files)) != len(files):
        raise ManifestError("Artifact directory and at least one unique file are required.")
    if classification not in ("unsigned-internal", "signed-candidate"):
        raise ManifestError("Unsupported artifact classification.")
    manifest_path = _safe_output_path(root, output)
    if manifest_path.exists():
        raise ManifestError("Manifest output already exists.")
    entries = []
    for relative in sorted(files):
        path = _relative_path(root, relative)
        entries.append({"path": relative, "size_bytes": path.stat().st_size, "sha256": _digest(path)})
    document = {
        "schema_version": SCHEMA_VERSION,
        "classification": classification,
        "warning": "Classification metadata is not a signature, malware verdict, or SmartScreen reputation.",
        "provenance": provenance,
        "files": entries,
    }
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return document


def verify_manifest(directory: Path, manifest: str) -> dict[str, Any]:
    root = directory.resolve(strict=True)
    manifest_path = _safe_output_path(root, manifest)
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise ManifestError("Manifest file is missing or unsafe.")
    try:
        document = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ManifestError("Manifest is unreadable or invalid JSON.") from exc
    if not isinstance(document, dict) or document.get("schema_version") != SCHEMA_VERSION:
        raise ManifestError("Unsupported manifest schema.")
    if document.get("classification") not in ("unsigned-internal", "signed-candidate"):
        raise ManifestError("Unexpected artifact classification.")
    files = document.get("files")
    if not isinstance(files, list) or not files:
        raise ManifestError("Manifest file list is empty or invalid.")

    seen: set[str] = set()
    for entry in files:
        if not isinstance(entry, dict):
            raise ManifestError("Invalid manifest file entry.")
        relative = entry.get("path")
        path = _relative_path(root, relative)
        if relative in seen:
            raise ManifestError("Manifest contains duplicate paths.")
        seen.add(relative)
        size = entry.get("size_bytes")
        digest = entry.get("sha256")
        if type(size) is not int or size < 0 or not isinstance(digest, str) or not SHA256_PATTERN.fullmatch(digest):
            raise ManifestError("Invalid size or SHA-256 digest.")
        if path.stat().st_size != size or _digest(path) != digest:
            raise ManifestError(f"Artifact integrity check failed: {relative}")

    actual: set[str] = set()
    for current, dirs, names in os.walk(root, followlinks=False):
        current_path = Path(current)
        for name in dirs:
            if (current_path / name).is_symlink():
                raise ManifestError("Symbolic links are not accepted in artifact directories.")
        for name in names:
            path = current_path / name
            relative = path.relative_to(root).as_posix()
            if path.is_symlink():
                raise ManifestError("Symbolic links are not accepted in artifact directories.")
            if relative != manifest:
                actual.add(relative)
    if actual != seen:
        raise ManifestError("Artifact directory contains missing or unlisted files.")
    return document


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Create or verify a staged Windows artifact SHA-256 manifest.")
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create")
    create.add_argument("--directory", type=Path, required=True)
    create.add_argument("--output", default="artifact-manifest.json")
    create.add_argument("--classification", choices=("unsigned-internal", "signed-candidate"), default="unsigned-internal")
    create.add_argument("--files", nargs="+", required=True)
    for name in ("repository", "commit", "ref", "workflow", "run-id", "run-attempt"):
        create.add_argument("--" + name, required=True)
    verify = commands.add_parser("verify")
    verify.add_argument("--directory", type=Path, required=True)
    verify.add_argument("--manifest", default="artifact-manifest.json")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "create":
            provenance = {key.replace("-", "_"): getattr(args, key.replace("-", "_")) for key in ("repository", "commit", "ref", "workflow", "run-id", "run-attempt")}
            create_manifest(args.directory, args.output, args.files, provenance, args.classification)
            print(f"Created manifest for {len(args.files)} file(s).")
        else:
            manifest = verify_manifest(args.directory, args.manifest)
            print(f"Verified {len(manifest['files'])} file(s).")
    except (ManifestError, OSError) as exc:
        print(f"Manifest check failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

import json
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("Usage: seed_transcript.py MEDIA_ID")

    data_directory = os.environ.get("AI_VIDEO_STUDIO_DATA_DIR")
    if not data_directory:
        raise SystemExit("AI_VIDEO_STUDIO_DATA_DIR must identify the E2E data directory.")

    database_path = Path(data_directory) / "studio.sqlite3"
    if not database_path.is_file():
        raise SystemExit("The app database was not created in the E2E data directory.")

    media_id = sys.argv[1]
    transcript_id = f"synthetic-e2e-{media_id}"
    alignment = {
        "contract_version": "media-presentation-v1",
        "canonical_domain": "player_presentation_seconds",
        "media_origin_seconds": 0.0,
        "media_origin_basis": "synthetic_fixture",
        "audio_offset_seconds": 0.0,
        "video_offset_seconds": 0.0,
        "transcript_offset_seconds": 0.0,
        "transcript_timestamp_basis": "synthetic_fixture",
        "streams": {},
    }
    segments = [
        {
            "start": 1.5,
            "end": 2.5,
            "text": "Synthetic E2E subtitle",
            "words": [],
        }
    ]

    with sqlite3.connect(database_path, timeout=15) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 15000")
        if not connection.execute("SELECT 1 FROM media WHERE id = ?", (media_id,)).fetchone():
            raise SystemExit("The imported synthetic media was not found in the app database.")
        connection.execute(
            "UPDATE media SET timeline_alignment_json = ? WHERE id = ?",
            (json.dumps(alignment), media_id),
        )
        connection.execute(
            """
            INSERT INTO transcriptions (
                id, media_id, language, language_probability, model_name, segments_json, created_at
            ) VALUES (?, ?, 'en', 1.0, 'synthetic-e2e', ?, ?)
            """,
            (
                transcript_id,
                media_id,
                json.dumps(segments),
                datetime.now(timezone.utc).isoformat(),
            ),
        )


if __name__ == "__main__":
    main()

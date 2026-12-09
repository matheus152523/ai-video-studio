from __future__ import annotations

import os
import sqlite3
from pathlib import Path


def data_directory() -> Path:
    configured = os.environ.get("AI_VIDEO_STUDIO_DATA_DIR")
    if configured:
        return Path(configured).expanduser()
    if os.name == "nt":
        root = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    else:
        root = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return root / "ai-video-studio"


def database_path() -> Path:
    return data_directory() / "studio.sqlite3"


def connect() -> sqlite3.Connection:
    path = database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA journal_mode = WAL")
    return connection


def initialize_database() -> None:
    with connect() as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS projects (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL CHECK(length(name) BETWEEN 1 AND 120),
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        project_columns = {row["name"] for row in connection.execute("PRAGMA table_info(projects)")}
        if "is_favorite" not in project_columns:
            connection.execute("ALTER TABLE projects ADD COLUMN is_favorite INTEGER NOT NULL DEFAULT 0 CHECK(is_favorite IN (0, 1))")
        if "is_archived" not in project_columns:
            connection.execute("ALTER TABLE projects ADD COLUMN is_archived INTEGER NOT NULL DEFAULT 0 CHECK(is_archived IN (0, 1))")
        if "tags_json" not in project_columns:
            connection.execute("ALTER TABLE projects ADD COLUMN tags_json TEXT NOT NULL DEFAULT '[]'")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS collections (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL UNIQUE COLLATE NOCASE CHECK(length(name) BETWEEN 1 AND 120),
                created_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS collection_projects (
                collection_id TEXT NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
                project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                created_at TEXT NOT NULL,
                PRIMARY KEY (collection_id, project_id)
            )
            """
        )
        connection.execute("CREATE INDEX IF NOT EXISTS idx_collection_projects_project ON collection_projects(project_id)")

        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS media (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                original_name TEXT NOT NULL,
                stored_path TEXT NOT NULL UNIQUE,
                size_bytes INTEGER NOT NULL CHECK(size_bytes > 0),
                sha256 TEXT NOT NULL,
                duration_seconds REAL NOT NULL CHECK(duration_seconds > 0),
                width INTEGER NOT NULL CHECK(width > 0),
                height INTEGER NOT NULL CHECK(height > 0),
                video_codec TEXT NOT NULL,
                audio_codec TEXT,
                timeline_alignment_json TEXT,
                imported_at TEXT NOT NULL
            )
            """
        )
        media_columns = {row["name"] for row in connection.execute("PRAGMA table_info(media)")}
        if "timeline_alignment_json" not in media_columns:
            connection.execute("ALTER TABLE media ADD COLUMN timeline_alignment_json TEXT")
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_media_project ON media(project_id, imported_at DESC)"
        )

        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS clips (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                media_id TEXT NOT NULL REFERENCES media(id) ON DELETE CASCADE,
                start_seconds REAL NOT NULL CHECK(start_seconds >= 0),
                end_seconds REAL NOT NULL CHECK(end_seconds > start_seconds),
                aspect_ratio TEXT NOT NULL DEFAULT 'original' CHECK(aspect_ratio IN ('original', '9:16', '16:9', '1:1')),
                fit_mode TEXT NOT NULL DEFAULT 'fit' CHECK(fit_mode IN ('fit', 'fill')),
                focal_x REAL NOT NULL DEFAULT 0.5 CHECK(focal_x >= 0 AND focal_x <= 1),
                focal_y REAL NOT NULL DEFAULT 0.5 CHECK(focal_y >= 0 AND focal_y <= 1),
                output_path TEXT NOT NULL UNIQUE,
                size_bytes INTEGER NOT NULL CHECK(size_bytes > 0),
                created_at TEXT NOT NULL,
                segments_json TEXT,
                playback_speed REAL NOT NULL DEFAULT 1 CHECK(playback_speed >= 0.5 AND playback_speed <= 2),
                quality_preset TEXT NOT NULL DEFAULT 'standard' CHECK(quality_preset IN ('compact', 'standard', 'high')),
                transition TEXT NOT NULL DEFAULT 'cut' CHECK(transition IN ('cut', 'crossfade')),
                transition_duration_seconds REAL NOT NULL DEFAULT 0 CHECK(transition_duration_seconds >= 0 AND transition_duration_seconds <= 1)
            )
            """
        )
        clip_columns = {row["name"] for row in connection.execute("PRAGMA table_info(clips)")}
        if "aspect_ratio" not in clip_columns:
            connection.execute("ALTER TABLE clips ADD COLUMN aspect_ratio TEXT NOT NULL DEFAULT 'original'")
        if "segments_json" not in clip_columns:
            connection.execute("ALTER TABLE clips ADD COLUMN segments_json TEXT")
        if "playback_speed" not in clip_columns:
            connection.execute("ALTER TABLE clips ADD COLUMN playback_speed REAL NOT NULL DEFAULT 1")
        if "quality_preset" not in clip_columns:
            connection.execute("ALTER TABLE clips ADD COLUMN quality_preset TEXT NOT NULL DEFAULT 'standard'")
        if "transition" not in clip_columns:
            connection.execute("ALTER TABLE clips ADD COLUMN transition TEXT NOT NULL DEFAULT 'cut'")
        if "transition_duration_seconds" not in clip_columns:
            connection.execute("ALTER TABLE clips ADD COLUMN transition_duration_seconds REAL NOT NULL DEFAULT 0")
        if "fit_mode" not in clip_columns:
            connection.execute("ALTER TABLE clips ADD COLUMN fit_mode TEXT NOT NULL DEFAULT 'fit'")
        if "focal_x" not in clip_columns:
            connection.execute("ALTER TABLE clips ADD COLUMN focal_x REAL NOT NULL DEFAULT 0.5")
        if "focal_y" not in clip_columns:
            connection.execute("ALTER TABLE clips ADD COLUMN focal_y REAL NOT NULL DEFAULT 0.5")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS clip_drafts (
                media_id TEXT PRIMARY KEY REFERENCES media(id) ON DELETE CASCADE,
                start_seconds REAL NOT NULL CHECK(start_seconds >= 0),
                end_seconds REAL NOT NULL CHECK(end_seconds > start_seconds),
                aspect_ratio TEXT NOT NULL DEFAULT 'original' CHECK(aspect_ratio IN ('original', '9:16', '16:9', '1:1')),
                fit_mode TEXT NOT NULL DEFAULT 'fit' CHECK(fit_mode IN ('fit', 'fill')),
                focal_x REAL NOT NULL DEFAULT 0.5 CHECK(focal_x >= 0 AND focal_x <= 1),
                focal_y REAL NOT NULL DEFAULT 0.5 CHECK(focal_y >= 0 AND focal_y <= 1),
                updated_at TEXT NOT NULL
            )
            """
        )
        draft_columns = {row["name"] for row in connection.execute("PRAGMA table_info(clip_drafts)")}
        if "aspect_ratio" not in draft_columns:
            connection.execute("ALTER TABLE clip_drafts ADD COLUMN aspect_ratio TEXT NOT NULL DEFAULT 'original'")
        if "fit_mode" not in draft_columns:
            connection.execute("ALTER TABLE clip_drafts ADD COLUMN fit_mode TEXT NOT NULL DEFAULT 'fit'")
        if "focal_x" not in draft_columns:
            connection.execute("ALTER TABLE clip_drafts ADD COLUMN focal_x REAL NOT NULL DEFAULT 0.5")
        if "focal_y" not in draft_columns:
            connection.execute("ALTER TABLE clip_drafts ADD COLUMN focal_y REAL NOT NULL DEFAULT 0.5")
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_clips_project ON clips(project_id, created_at DESC)"
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS tasks (
                id TEXT PRIMARY KEY,
                kind TEXT NOT NULL,
                project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                media_id TEXT NOT NULL REFERENCES media(id) ON DELETE CASCADE,
                status TEXT NOT NULL,
                progress REAL NOT NULL DEFAULT 0 CHECK(progress >= 0 AND progress <= 100),
                message TEXT NOT NULL,
                error_message TEXT,
                result_id TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS transcriptions (
                id TEXT PRIMARY KEY,
                media_id TEXT NOT NULL REFERENCES media(id) ON DELETE CASCADE,
                language TEXT,
                language_probability REAL,
                model_name TEXT NOT NULL,
                segments_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        transcription_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(transcriptions)")
        }
        if "asr_metadata_json" not in transcription_columns:
            connection.execute("ALTER TABLE transcriptions ADD COLUMN asr_metadata_json TEXT")
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_transcriptions_media ON transcriptions(media_id, created_at DESC)"
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS transcript_segment_edit_history (
                transcription_id TEXT NOT NULL REFERENCES transcriptions(id) ON DELETE CASCADE,
                segment_index INTEGER NOT NULL CHECK(segment_index >= 0),
                revision INTEGER NOT NULL CHECK(revision >= 0),
                text TEXT NOT NULL CHECK(length(text) <= 500),
                created_at TEXT NOT NULL,
                PRIMARY KEY (transcription_id, segment_index, revision)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS transcript_segment_edit_state (
                transcription_id TEXT NOT NULL REFERENCES transcriptions(id) ON DELETE CASCADE,
                segment_index INTEGER NOT NULL CHECK(segment_index >= 0),
                current_revision INTEGER NOT NULL CHECK(current_revision >= 0),
                PRIMARY KEY (transcription_id, segment_index)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS semantic_embeddings (
                transcription_id TEXT NOT NULL REFERENCES transcriptions(id) ON DELETE CASCADE,
                segment_index INTEGER NOT NULL CHECK(segment_index >= 0),
                content_fingerprint TEXT NOT NULL,
                model_digest TEXT NOT NULL,
                engine_version TEXT NOT NULL,
                vector_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY (transcription_id, segment_index, content_fingerprint, model_digest, engine_version)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS semantic_search_jobs (
                id TEXT PRIMARY KEY,
                query TEXT NOT NULL,
                limit_count INTEGER NOT NULL DEFAULT 100 CHECK(limit_count BETWEEN 1 AND 250),
                status TEXT NOT NULL CHECK(status IN ('queued', 'running', 'cancel_requested', 'completed', 'failed', 'cancelled')),
                progress REAL NOT NULL DEFAULT 0 CHECK(progress >= 0 AND progress <= 100),
                results_json TEXT,
                error_message TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS local_highlight_cache (
                transcription_id TEXT NOT NULL REFERENCES transcriptions(id) ON DELETE CASCADE,
                transcript_fingerprint TEXT NOT NULL,
                model_digest TEXT NOT NULL,
                model_name TEXT NOT NULL,
                engine_version TEXT NOT NULL,
                results_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY (transcription_id, transcript_fingerprint, model_digest, engine_version)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS local_highlight_jobs (
                task_id TEXT PRIMARY KEY REFERENCES tasks(id) ON DELETE CASCADE,
                transcription_id TEXT NOT NULL REFERENCES transcriptions(id) ON DELETE CASCADE,
                transcript_fingerprint TEXT NOT NULL,
                model_name TEXT NOT NULL,
                model_digest TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS local_clip_metadata_cache (
                transcription_id TEXT NOT NULL REFERENCES transcriptions(id) ON DELETE CASCADE,
                transcript_fingerprint TEXT NOT NULL,
                model_digest TEXT NOT NULL,
                model_name TEXT NOT NULL,
                engine_version TEXT NOT NULL,
                start_seconds REAL NOT NULL CHECK(start_seconds >= 0),
                end_seconds REAL NOT NULL CHECK(end_seconds > start_seconds),
                style TEXT NOT NULL CHECK(style IN ('balanced','curiosity','educational','playful')),
                result_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY (transcription_id, transcript_fingerprint, model_digest, engine_version, start_seconds, end_seconds, style)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS local_clip_metadata_jobs (
                task_id TEXT PRIMARY KEY REFERENCES tasks(id) ON DELETE CASCADE,
                transcription_id TEXT NOT NULL REFERENCES transcriptions(id) ON DELETE CASCADE,
                transcript_fingerprint TEXT NOT NULL,
                model_name TEXT NOT NULL,
                model_digest TEXT NOT NULL,
                start_seconds REAL NOT NULL,
                end_seconds REAL NOT NULL,
                style TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS audio_analysis_cache (
                cache_key TEXT PRIMARY KEY,
                media_id TEXT NOT NULL REFERENCES media(id) ON DELETE CASCADE,
                analyzer_version TEXT NOT NULL,
                threshold_dbfs REAL NOT NULL,
                min_silence_seconds REAL NOT NULL,
                window_seconds REAL NOT NULL DEFAULT 1.0,
                result_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS audio_analysis_jobs (
                task_id TEXT PRIMARY KEY REFERENCES tasks(id) ON DELETE CASCADE,
                cache_key TEXT NOT NULL,
                threshold_dbfs REAL NOT NULL,
                min_silence_seconds REAL NOT NULL,
                window_seconds REAL NOT NULL DEFAULT 1.0
            )
            """
        )
        audio_cache_columns = {row["name"] for row in connection.execute("PRAGMA table_info(audio_analysis_cache)")}
        if "window_seconds" not in audio_cache_columns:
            connection.execute("ALTER TABLE audio_analysis_cache ADD COLUMN window_seconds REAL NOT NULL DEFAULT 1.0")
        audio_job_columns = {row["name"] for row in connection.execute("PRAGMA table_info(audio_analysis_jobs)")}
        if "window_seconds" not in audio_job_columns:
            connection.execute("ALTER TABLE audio_analysis_jobs ADD COLUMN window_seconds REAL NOT NULL DEFAULT 1.0")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS visual_analysis_cache (
                cache_key TEXT PRIMARY KEY,
                media_id TEXT NOT NULL REFERENCES media(id) ON DELETE CASCADE,
                analyzer_version TEXT NOT NULL,
                sensitivity REAL NOT NULL,
                minimum_event_gap_seconds REAL NOT NULL,
                result_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS visual_analysis_jobs (
                task_id TEXT PRIMARY KEY REFERENCES tasks(id) ON DELETE CASCADE,
                cache_key TEXT NOT NULL,
                sensitivity REAL NOT NULL,
                minimum_event_gap_seconds REAL NOT NULL
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_tasks_project ON tasks(project_id, created_at DESC)"
        )
        connection.execute(
            """
            UPDATE semantic_search_jobs
            SET status = 'failed', error_message = 'Busca local interrompida pela reinicialização do serviço.',
                updated_at = CURRENT_TIMESTAMP
            WHERE status IN ('queued', 'running', 'cancel_requested')
            """
        )
        connection.execute(
            """
            UPDATE tasks
            SET status = 'failed',
                message = 'Local task stopped when the service restarted.',
                error_message = 'The in-process task was interrupted by a service restart.',
                updated_at = CURRENT_TIMESTAMP
            WHERE status IN ('queued', 'running')
            """
        )
        connection.execute(
            """
            UPDATE tasks
            SET status = 'cancelled',
                message = 'Cancellation completed when the local service restarted.',
                error_message = NULL,
                updated_at = CURRENT_TIMESTAMP
            WHERE status = 'cancel_requested'
            """
        )


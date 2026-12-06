from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime, timezone
from typing import Any

from . import local_ai
from .database import connect

EMBEDDING_ENGINE_VERSION = "ollama-embedding-v1"
BATCH_SIZE = 32
MAX_RESULTS = 250


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _set_job(job_id: str, **fields: Any) -> None:
    allowed = {"status", "progress", "results_json", "error_message"}
    if not fields or set(fields) - allowed:
        raise ValueError("Unsupported semantic search job update")
    assignments = ", ".join(f"{key} = ?" for key in fields)
    values = list(fields.values()) + [_now(), job_id]
    with connect() as connection:
        connection.execute(
            f"UPDATE semantic_search_jobs SET {assignments}, updated_at = ? WHERE id = ?",
            values,
        )


def _was_cancelled(job_id: str) -> bool:
    with connect() as connection:
        row = connection.execute(
            "SELECT status FROM semantic_search_jobs WHERE id = ?", (job_id,)
        ).fetchone()
    return row is None or row["status"] in {"cancel_requested", "cancelled"}


def _cosine(left: list[float], right: list[float]) -> float:
    if len(left) != len(right) or not left:
        return 0.0
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return max(-1.0, min(1.0, dot / (left_norm * right_norm)))


def run_local_semantic_search(job_id: str) -> None:
    with connect() as connection:
        job = connection.execute(
            "SELECT query, limit_count, status FROM semantic_search_jobs WHERE id = ?",
            (job_id,),
        ).fetchone()
        if not job or job["status"] == "cancelled":
            return
        if job["status"] == "cancel_requested":
            connection.execute(
                "UPDATE semantic_search_jobs SET status = 'cancelled', error_message = NULL, updated_at = ? WHERE id = ?",
                (_now(), job_id),
            )
            return
        connection.execute(
            "UPDATE semantic_search_jobs SET status = 'running', progress = 1, updated_at = ? WHERE id = ?",
            (_now(), job_id),
        )
        transcripts = connection.execute(
            """
            SELECT t.id AS transcription_id, t.media_id, t.language, t.segments_json,
                   m.original_name AS media_name, p.id AS project_id, p.name AS project_name
            FROM transcriptions AS t
            JOIN media AS m ON m.id = t.media_id
            JOIN projects AS p ON p.id = m.project_id
            ORDER BY t.created_at DESC
            """
        ).fetchall()

    segments: list[dict[str, Any]] = []
    for row in transcripts:
        parsed = json.loads(row["segments_json"])
        for index, segment in enumerate(parsed):
            text = str(segment.get("text", "")).strip()
            if not text:
                continue
            fingerprint = hashlib.sha256(text.encode("utf-8")).hexdigest()
            segments.append({
                "transcription_id": row["transcription_id"],
                "segment_index": index,
                "content_fingerprint": fingerprint,
                "text": text[:2000],
                "start_seconds": float(segment["start"]),
                "end_seconds": float(segment["end"]),
                "media_id": row["media_id"],
                "media_name": row["media_name"],
                "project_id": row["project_id"],
                "project_name": row["project_name"],
                "language": row["language"],
            })

    if _was_cancelled(job_id):
        _set_job(job_id, status="cancelled", error_message=None)
        return
    if not segments:
        _set_job(job_id, status="completed", progress=100, results_json="[]", error_message=None)
        return

    try:
        model = local_ai.resolve_embedding_model()
        query_vector = local_ai.embed_texts([job["query"]], model)[0]
        _set_job(job_id, progress=8)
        cached: dict[tuple[str, int, str], list[float]] = {}
        transcript_ids = list({segment["transcription_id"] for segment in segments})
        with connect() as connection:
            for offset in range(0, len(transcript_ids), 400):
                group = transcript_ids[offset : offset + 400]
                placeholders = ",".join("?" for _ in group)
                rows = connection.execute(
                    f"""
                    SELECT transcription_id, segment_index, content_fingerprint, vector_json
                    FROM semantic_embeddings
                    WHERE model_digest = ? AND engine_version = ?
                        AND transcription_id IN ({placeholders})
                    """,
                    [model.digest, EMBEDDING_ENGINE_VERSION, *group],
                ).fetchall()
                for row in rows:
                    try:
                        vector = json.loads(row["vector_json"])
                        if isinstance(vector, list) and vector:
                            cached[(row["transcription_id"], row["segment_index"], row["content_fingerprint"])] = vector
                    except (TypeError, json.JSONDecodeError):
                        continue

        missing = [
            segment for segment in segments
            if (segment["transcription_id"], segment["segment_index"], segment["content_fingerprint"]) not in cached
        ]
        for offset in range(0, len(missing), BATCH_SIZE):
            if _was_cancelled(job_id):
                _set_job(job_id, status="cancelled", error_message=None)
                return
            batch = missing[offset : offset + BATCH_SIZE]
            vectors = local_ai.embed_texts([item["text"] for item in batch], model)
            with connect() as connection:
                for item, vector in zip(batch, vectors):
                    key = (item["transcription_id"], item["segment_index"], item["content_fingerprint"])
                    cached[key] = vector
                    connection.execute(
                        """
                        DELETE FROM semantic_embeddings
                        WHERE transcription_id = ? AND segment_index = ?
                            AND model_digest = ? AND engine_version = ?
                            AND content_fingerprint != ?
                        """,
                        (*key[:2], model.digest, EMBEDDING_ENGINE_VERSION, key[2]),
                    )
                    connection.execute(
                        """
                        INSERT OR REPLACE INTO semantic_embeddings (
                            transcription_id, segment_index, content_fingerprint,
                            model_digest, engine_version, vector_json, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (*key, model.digest, EMBEDDING_ENGINE_VERSION,
                         json.dumps(vector, separators=(",", ":")), _now()),
                    )
            progress = 8 + 82 * min(offset + len(batch), max(1, len(missing))) / max(1, len(missing))
            _set_job(job_id, progress=progress)

        if _was_cancelled(job_id):
            _set_job(job_id, status="cancelled", error_message=None)
            return

        ranked = []
        for segment in segments:
            key = (segment["transcription_id"], segment["segment_index"], segment["content_fingerprint"])
            vector = cached.get(key)
            if not vector:
                continue
            ranked.append({
                **{name: segment[name] for name in (
                    "transcription_id", "media_id", "media_name", "project_id",
                    "project_name", "language", "start_seconds", "end_seconds", "text"
                )},
                "similarity": _cosine(query_vector, vector),
            })
        ranked.sort(key=lambda item: (-item["similarity"], item["start_seconds"]))
        results = ranked[: min(MAX_RESULTS, max(1, int(job["limit_count"])))]
        _set_job(
            job_id,
            status="completed",
            progress=100,
            results_json=json.dumps(results, ensure_ascii=False),
            error_message=None,
        )
    except local_ai.LocalAIError as error:
        _set_job(job_id, status="failed", error_message=str(error))
    except Exception:
        _set_job(
            job_id,
            status="failed",
            error_message="A busca semântica local falhou ao processar a transcrição.",
        )

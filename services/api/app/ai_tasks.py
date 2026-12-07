from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

from . import local_ai
from .database import connect


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _finish_cancelled(task_id: str) -> None:
    with connect() as connection:
        connection.execute(
            """
            UPDATE tasks SET status='cancelled', progress=0,
                message='Análise local cancelada.', error_message=NULL,
                updated_at=? WHERE id=? AND status IN ('running','cancel_requested')
            """,
            (_now(), task_id),
        )


def run_local_highlight_task(task_id: str) -> None:
    with connect() as connection:
        task = connection.execute(
            """
            SELECT t.id, t.status, j.transcription_id, j.transcript_fingerprint,
                   j.model_name, j.model_digest
            FROM tasks AS t
            JOIN local_highlight_jobs AS j ON j.task_id=t.id
            WHERE t.id=? AND t.kind='highlight_analysis'
            """,
            (task_id,),
        ).fetchone()
        if not task or task["status"] != "queued":
            return
        transcript = connection.execute(
            "SELECT segments_json FROM transcriptions WHERE id=?",
            (task["transcription_id"],),
        ).fetchone()
        if not transcript:
            connection.execute(
                "UPDATE tasks SET status='failed', message='Análise falhou.', error_message='A transcrição não existe mais.', updated_at=? WHERE id=?",
                (_now(), task_id),
            )
            return
        connection.execute(
            "UPDATE tasks SET status='running', progress=0, message='Analisando com modelo local.', updated_at=? WHERE id=?",
            (_now(), task_id),
        )

    def update_progress(progress: float) -> bool:
        with connect() as connection:
            cursor = connection.execute(
                """
                UPDATE tasks SET progress=?, updated_at=?
                WHERE id=? AND status='running'
                """,
                (max(0.0, min(95.0, progress)), _now(), task_id),
            )
            return cursor.rowcount == 0

    try:
        current_model = local_ai.resolve_model()
        if current_model.name != task["model_name"] or current_model.digest != task["model_digest"]:
            raise local_ai.LocalAIUnavailable(
                "O modelo Ollama mudou enquanto a análise aguardava. Inicie novamente."
            )
        fingerprint = hashlib.sha256(transcript["segments_json"].encode("utf-8")).hexdigest()
        if fingerprint != task["transcript_fingerprint"]:
            raise local_ai.LocalAIInputError(
                "A transcrição mudou enquanto a análise aguardava. Inicie novamente."
            )
        suggestions = local_ai.suggest_highlights(
            json.loads(transcript["segments_json"]),
            current_model,
            update_progress,
        )
        with connect() as connection:
            current = connection.execute(
                "SELECT status FROM tasks WHERE id=?", (task_id,)
            ).fetchone()
            latest = connection.execute(
                "SELECT segments_json FROM transcriptions WHERE id=?",
                (task["transcription_id"],),
            ).fetchone()
            if not current or current["status"] != "running":
                if current and current["status"] == "cancel_requested":
                    connection.execute(
                        """
                        UPDATE tasks SET status='cancelled', progress=0,
                            message='Análise local cancelada.', error_message=NULL,
                            updated_at=? WHERE id=? AND status='cancel_requested'
                        """,
                        (_now(), task_id),
                    )
                return
            if not latest or hashlib.sha256(latest["segments_json"].encode("utf-8")).hexdigest() != fingerprint:
                connection.execute(
                    "UPDATE tasks SET status='failed', message='Análise descartada.', error_message='A transcrição foi editada durante a análise.', updated_at=? WHERE id=?",
                    (_now(), task_id),
                )
                return
            connection.execute(
                """
                INSERT OR REPLACE INTO local_highlight_cache (
                    transcription_id, transcript_fingerprint, model_digest,
                    model_name, engine_version, results_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    task["transcription_id"],
                    fingerprint,
                    task["model_digest"],
                    task["model_name"],
                    local_ai.ENGINE_VERSION,
                    json.dumps(suggestions, ensure_ascii=False, separators=(",", ":")),
                    _now(),
                ),
            )
            connection.execute(
                """
                UPDATE tasks SET status='completed', progress=100,
                    message='Análise local concluída.', error_message=NULL,
                    result_id=?, updated_at=? WHERE id=?
                """,
                (task["transcription_id"], _now(), task_id),
            )
    except local_ai.LocalAICancelled:
        _finish_cancelled(task_id)
    except local_ai.LocalAIError as error:
        message = str(error).strip() or "A análise com o modelo local falhou."
        with connect() as connection:
            connection.execute(
                """
                UPDATE tasks SET status='failed', message='Análise local falhou.',
                    error_message=?, updated_at=? WHERE id=?
                """,
                (message[:500], _now(), task_id),
            )
    except Exception:
        with connect() as connection:
            connection.execute(
                """
                UPDATE tasks SET status='failed', message='Análise local falhou.',
                    error_message='Erro interno no processamento local.', updated_at=?
                WHERE id=?
                """,
                (_now(), task_id),
            )


def run_local_metadata_task(task_id: str) -> None:
    with connect() as connection:
        task = connection.execute(
            """
            SELECT t.id, t.status, j.transcription_id, j.transcript_fingerprint,
                   j.model_name, j.model_digest, j.start_seconds, j.end_seconds, j.style,
                   m.timeline_alignment_json
            FROM tasks AS t
            JOIN local_clip_metadata_jobs AS j ON j.task_id=t.id
            JOIN media AS m ON m.id=t.media_id
            WHERE t.id=? AND t.kind='metadata_generation'
            """,
            (task_id,),
        ).fetchone()
        if not task or task["status"] != "queued":
            return
        transcript = connection.execute(
            "SELECT segments_json FROM transcriptions WHERE id=?",
            (task["transcription_id"],),
        ).fetchone()
        if not transcript:
            connection.execute(
                "UPDATE tasks SET status='failed', message='Geração de metadados falhou.', error_message='A transcrição não existe mais.', updated_at=? WHERE id=?",
                (_now(), task_id),
            )
            return
        connection.execute(
            "UPDATE tasks SET status='running', progress=5, message='Gerando propostas com modelo local.', updated_at=? WHERE id=?",
            (_now(), task_id),
        )

    try:
        current_model = local_ai.resolve_model()
        if current_model.name != task["model_name"] or current_model.digest != task["model_digest"]:
            raise local_ai.LocalAIUnavailable("O modelo local mudou enquanto os metadados aguardavam. Inicie novamente.")
        fingerprint = hashlib.sha256(transcript["segments_json"].encode("utf-8")).hexdigest()
        if fingerprint != task["transcript_fingerprint"]:
            raise local_ai.LocalAIInputError("A transcrição mudou enquanto os metadados aguardavam. Inicie novamente.")
        segments = json.loads(transcript["segments_json"])
        alignment = json.loads(task["timeline_alignment_json"]) if task["timeline_alignment_json"] else None
        transcript_offset = alignment.get("transcript_offset_seconds") if alignment else None
        if isinstance(transcript_offset, bool) or not isinstance(transcript_offset, (int, float)):
            raise local_ai.LocalAIInputError(
                "Transcript-to-player alignment is unknown; local metadata cannot select a matching interval safely."
            )
        local_start_seconds = float(task["start_seconds"]) - float(transcript_offset)
        local_end_seconds = float(task["end_seconds"]) - float(transcript_offset)
        selected = [
            segment for segment in segments
            if float(segment.get("end", 0)) > local_start_seconds
            and float(segment.get("start", 0)) < local_end_seconds
        ]
        result = local_ai.generate_clip_metadata(selected, current_model, task["style"])
        with connect() as connection:
            current = connection.execute("SELECT status FROM tasks WHERE id=?", (task_id,)).fetchone()
            latest = connection.execute(
                "SELECT segments_json FROM transcriptions WHERE id=?",
                (task["transcription_id"],),
            ).fetchone()
            if not current or current["status"] != "running":
                if current and current["status"] == "cancel_requested":
                    connection.execute(
                        "UPDATE tasks SET status='cancelled', progress=0, message='Geração de metadados cancelada.', error_message=NULL, updated_at=? WHERE id=? AND status='cancel_requested'",
                        (_now(), task_id),
                    )
                return
            if not latest or hashlib.sha256(latest["segments_json"].encode("utf-8")).hexdigest() != fingerprint:
                connection.execute(
                    "UPDATE tasks SET status='failed', message='Proposta descartada.', error_message='A transcrição foi editada durante a geração.', updated_at=? WHERE id=?",
                    (_now(), task_id),
                )
                return
            connection.execute(
                """
                INSERT OR REPLACE INTO local_clip_metadata_cache (
                    transcription_id, transcript_fingerprint, model_digest, model_name,
                    engine_version, start_seconds, end_seconds, style, result_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    task["transcription_id"], fingerprint, task["model_digest"],
                    task["model_name"], local_ai.METADATA_ENGINE_VERSION,
                    task["start_seconds"], task["end_seconds"], task["style"],
                    json.dumps(result, ensure_ascii=False, separators=(",", ":")), _now(),
                ),
            )
            connection.execute(
                """
                UPDATE tasks SET status='completed', progress=100,
                    message='Propostas de metadados prontas para revisão.', error_message=NULL,
                    result_id=?, updated_at=? WHERE id=?
                """,
                (task["transcription_id"], _now(), task_id),
            )
    except local_ai.LocalAICancelled:
        _finish_cancelled(task_id)
    except local_ai.LocalAIError as error:
        message = str(error).strip() or "A geração de metadados locais falhou."
        with connect() as connection:
            connection.execute(
                "UPDATE tasks SET status='failed', message='Geração de metadados falhou.', error_message=?, updated_at=? WHERE id=?",
                (message[:500], _now(), task_id),
            )
    except Exception:
        with connect() as connection:
            connection.execute(
                "UPDATE tasks SET status='failed', message='Geração de metadados falhou.', error_message='Erro interno no processamento local.', updated_at=? WHERE id=?",
                (_now(), task_id),
            )

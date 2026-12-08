from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

from . import local_ai
from .database import connect
from .clip_intelligence_deterministic import (
    DeterministicClipCancelled,
    DeterministicClipConfigError,
    DeterministicClipError,
    DeterministicClipInputError,
    ENGINE_VERSION as DETERMINISTIC_RANKER_VERSION,
    TemporalAlignmentContext,
    suggest_deterministic_highlights,
)
from .media_timeline import TimelineAlignment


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


def _bound_highlights_to_media(
    highlights: list[dict],
    duration_seconds: float,
    alignment_data: dict,
) -> list[dict]:
    """Clip transcript-local proposals to the physical player timeline."""
    offset = alignment_data.get("transcript_offset_seconds")
    if isinstance(offset, bool) or not isinstance(offset, (int, float)):
        raise ValueError("Transcript-to-player alignment is unknown.")
    if duration_seconds <= 0:
        raise ValueError("Physical media duration must be positive.")
    timeline = TimelineAlignment(
        audio_offset_seconds=alignment_data.get("audio_offset_seconds"),
        video_offset_seconds=alignment_data.get("video_offset_seconds"),
        transcript_offset_seconds=float(offset),
    )
    bounded: list[dict] = []
    for original in highlights:
        item = dict(original)
        source_start = float(item["start_seconds"])
        source_end = float(item["end_seconds"])
        media_start = max(0.0, timeline.to_media_time(source_start, "transcript"))
        media_end = min(duration_seconds, timeline.to_media_time(source_end, "transcript"))
        if media_end <= media_start:
            continue
        item["start_seconds"] = timeline.from_media_time(media_start, "transcript")
        item["end_seconds"] = timeline.from_media_time(media_end, "transcript")
        duplicate = item.get("duplicate_of_start_seconds")
        if duplicate is not None:
            duplicate_media_time = timeline.to_media_time(float(duplicate), "transcript")
            duplicate_media_time = min(duration_seconds, max(0.0, duplicate_media_time))
            item["duplicate_of_start_seconds"] = timeline.from_media_time(
                duplicate_media_time, "transcript"
            )
        bounded.append(item)
    return bounded


def run_local_highlight_task(task_id: str) -> None:
    with connect() as connection:
        task = connection.execute(
            """
            SELECT t.id, t.status, j.transcription_id, j.transcript_fingerprint,
                   j.model_name, j.model_digest, m.duration_seconds, m.timeline_alignment_json
            FROM tasks AS t
            JOIN local_highlight_jobs AS j ON j.task_id=t.id
            JOIN media AS m ON m.id=t.media_id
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
            "UPDATE tasks SET status='running', progress=0, message='Analisando localmente.', updated_at=? WHERE id=?",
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
        fingerprint = hashlib.sha256(transcript["segments_json"].encode("utf-8")).hexdigest()
        if fingerprint != task["transcript_fingerprint"]:
            raise local_ai.LocalAIInputError(
                "A transcrição mudou enquanto a análise aguardava. Inicie novamente."
            )
        segments = json.loads(transcript["segments_json"])
        alignment_data = (
            json.loads(task["timeline_alignment_json"]) if task["timeline_alignment_json"] else None
        )
        if not alignment_data or alignment_data.get("transcript_offset_seconds") is None:
            raise ValueError("Transcript-to-player alignment is unknown.")
        engine_version = local_ai.ENGINE_VERSION
        if task["model_name"] == DETERMINISTIC_RANKER_VERSION:
            temporal_alignment = TemporalAlignmentContext(
                timeline_basis="transcript_local_seconds",
                transcript_offset_seconds=alignment_data.get("transcript_offset_seconds"),
                audio_offset_seconds=alignment_data.get("audio_offset_seconds"),
                video_offset_seconds=alignment_data.get("video_offset_seconds"),
                offsets_verified=True,
            )
            suggestions = suggest_deterministic_highlights(
                segments,
                alignment=temporal_alignment,
                on_progress=update_progress,
            )
            suggestions = _bound_highlights_to_media(
                suggestions, float(task["duration_seconds"]), alignment_data
            )
            engine_version = DETERMINISTIC_RANKER_VERSION
        else:
            current_model = local_ai.resolve_model()
            if current_model.name != task["model_name"] or current_model.digest != task["model_digest"]:
                raise local_ai.LocalAIUnavailable(
                    "O modelo Ollama mudou enquanto a análise aguardava. Inicie novamente."
                )
            suggestions = local_ai.suggest_highlights(
                segments,
                current_model,
                update_progress,
            )
            suggestions = _bound_highlights_to_media(
                suggestions, float(task["duration_seconds"]), alignment_data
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
                    engine_version,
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
    except DeterministicClipCancelled:
        _finish_cancelled(task_id)
    except DeterministicClipInputError:
        error_detail = "Entrada inválida para o ranker determinístico (DeterministicClipInputError)."
        with connect() as connection:
            connection.execute(
                """
                UPDATE tasks SET status='failed', message='A transcrição contém dados inválidos.',
                    error_message=?, updated_at=? WHERE id=?
                """,
                (error_detail, _now(), task_id),
            )
    except DeterministicClipConfigError:
        error_detail = "Configuração inválida do ranker determinístico (DeterministicClipConfigError)."
        with connect() as connection:
            connection.execute(
                """
                UPDATE tasks SET status='failed', message='Configuração da análise inválida.',
                    error_message=?, updated_at=? WHERE id=?
                """,
                (error_detail, _now(), task_id),
            )
    except DeterministicClipError as error:
        error_detail = f"Falha determinística ({type(error).__name__})."
        with connect() as connection:
            connection.execute(
                """
                UPDATE tasks SET status='failed', message='Análise determinística falhou.',
                    error_message=?, updated_at=? WHERE id=?
                """,
                (error_detail[:200], _now(), task_id),
            )
    except (TypeError, ValueError, OverflowError) as error:
        error_detail = f"Dados locais inválidos ({type(error).__name__})."
        with connect() as connection:
            connection.execute(
                """
                UPDATE tasks SET status='failed', message='Análise local falhou na validação.',
                    error_message=?, updated_at=? WHERE id=?
                """,
                (error_detail[:200], _now(), task_id),
            )
    except local_ai.LocalAIError as error:
        error_detail = f"Ranker legado indisponível ou inválido ({type(error).__name__})."
        with connect() as connection:
            connection.execute(
                """
                UPDATE tasks SET status='failed', message='Análise local falhou.',
                    error_message=?, updated_at=? WHERE id=?
                """,
                (error_detail[:200], _now(), task_id),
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

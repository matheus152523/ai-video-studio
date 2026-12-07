"""Narrative boundary refinement preventing mid-word, mid-sentence, or orphan-context cuts."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Sequence

from .candidates import RawWindow, compute_inter_segment_gaps, has_sentence_closure
from .contracts import NormalizedSegment, RankerConfig, TemporalAlignmentContext

# Anaphoric / dependent discourse openings that indicate a clip starts mid-argument
_CONTINUATION_OPENING_RE = re.compile(
    r"^(?:por\s+isso|isso\s+aí|isso\s+mesmo|isso\b|então\b|mas\s+aí|e\s+aí|daí\b|"
    r"ou\s+seja|portanto\b|ademais\b|além\s+disso|porque\b|because\s+of\s+that|"
    r"that's\s+why|so\s+anyway|therefore\b|por\s+eso|entonces\b|sin\s+embargo)\b",
    re.IGNORECASE,
)

# Trailing conjunctions / incomplete clause endings
_INCOMPLETE_ENDING_RE = re.compile(
    r"\b(?:porque|mas|porém|entretanto|contudo|e|ou|que|quando|se|como|para|"
    r"because|but|however|and|or|that|when|if|which|aunque|pero|y|que)\s*[,;:\-–—]*$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class RefinedWindow:
    """Candidate span after narrative boundary alignment and acoustic roll margins."""

    start_index: int
    end_index: int
    start_seconds: float
    end_seconds: float
    text: str
    anchor_reason: str
    boundary_flags: dict[str, bool]
    timeline_basis: str


def starts_with_continuation(text: str) -> bool:
    stripped = text.strip()
    return bool(stripped and _CONTINUATION_OPENING_RE.search(stripped))


def ends_mid_thought(text: str) -> bool:
    stripped = text.strip()
    if not stripped:
        return True
    if has_sentence_closure(stripped):
        return False
    return bool(_INCOMPLETE_ENDING_RE.search(stripped))


def extract_window_text(
    segments: Sequence[NormalizedSegment],
    start_index: int,
    end_index: int,
) -> str:
    return " ".join(
        segments[idx].text
        for idx in range(start_index, end_index + 1)
        if segments[idx].text
    ).strip()


def compute_exact_speech_bounds(
    segments: Sequence[NormalizedSegment],
    start_index: int,
    end_index: int,
) -> tuple[float, float, bool]:
    """Return ``(speech_start, speech_end, used_word_timestamps)`` without splitting words."""
    first = segments[start_index]
    last = segments[end_index]
    used_words = False

    if first.words:
        speech_start = first.words[0].start
        used_words = True
    else:
        speech_start = first.start

    if last.words:
        speech_end = last.words[-1].end
        used_words = True
    else:
        speech_end = last.end

    speech_start = min(speech_start, first.start) if speech_start < first.start else speech_start
    speech_end = max(speech_end, last.end) if speech_end > last.end else speech_end
    if speech_end <= speech_start:
        speech_start, speech_end = first.start, last.end
    return speech_start, speech_end, used_words


def refine_narrative_boundaries(
    window: RawWindow,
    segments: Sequence[NormalizedSegment],
    config: RankerConfig,
    alignment: TemporalAlignmentContext,
    *,
    gaps: Sequence[float] | None = None,
) -> RefinedWindow:
    """Align window boundaries to complete sentences/pauses and safe acoustic roll margins."""
    n = len(segments)
    if gaps is None:
        gaps = compute_inter_segment_gaps(segments)

    start_idx = window.start_index
    end_idx = window.end_index
    retracted_from_continuation = False
    extended_to_closure = False

    # 1. Anti-anaphora retraction (up to 3 preceding segments within max_duration_seconds)
    max_lookback = max(0, start_idx - 3)
    while start_idx > max_lookback and starts_with_continuation(segments[start_idx].text):
        candidate_start = start_idx - 1
        candidate_dur = segments[end_idx].end - segments[candidate_start].start
        if candidate_dur > config.max_duration_seconds:
            break
        start_idx = candidate_start
        retracted_from_continuation = True
        if start_idx == 0 or gaps[start_idx] >= config.min_pause_seconds or has_sentence_closure(
            segments[start_idx - 1].text
        ):
            break

    # 2. Syntactic closure extension (up to 3 following segments within max_duration_seconds)
    max_lookahead = min(n - 1, end_idx + 3)
    while end_idx < max_lookahead and not has_sentence_closure(segments[end_idx].text):
        if (
            end_idx + 1 < n
            and gaps[end_idx + 1] >= config.min_pause_seconds
            and not ends_mid_thought(segments[end_idx].text)
        ):
            break
        candidate_end = end_idx + 1
        candidate_dur = segments[candidate_end].end - segments[start_idx].start
        if candidate_dur > config.max_duration_seconds:
            break
        end_idx = candidate_end
        extended_to_closure = True

    # 3. Compute speech bounds (word-aligned when available) + safe pre/post roll
    speech_start, speech_end, used_words = compute_exact_speech_bounds(segments, start_idx, end_idx)

    if start_idx == 0:
        max_pre = min(config.pre_roll_seconds, speech_start)
    else:
        prev_end = segments[start_idx - 1].end
        available_pre_gap = max(0.0, speech_start - prev_end)
        max_pre = min(config.pre_roll_seconds, available_pre_gap * 0.5)

    if end_idx >= n - 1:
        max_post = config.post_roll_seconds
    else:
        next_start = segments[end_idx + 1].start
        available_post_gap = max(0.0, next_start - speech_end)
        max_post = min(config.post_roll_seconds, available_post_gap * 0.5)

    final_start = max(0.0, speech_start - max_pre)
    final_end = max(final_start + 1e-3, speech_end + max_post)
    text = extract_window_text(segments, start_idx, end_idx)

    aligned_start_pause = start_idx == 0 or gaps[start_idx] >= config.min_pause_seconds
    aligned_start_sentence = start_idx == 0 or has_sentence_closure(segments[start_idx - 1].text)
    aligned_end_sentence = has_sentence_closure(segments[end_idx].text)
    aligned_end_pause = end_idx == n - 1 or (
        end_idx + 1 < n and gaps[end_idx + 1] >= config.min_pause_seconds
    )

    boundary_flags = {
        "aligned_start_pause": aligned_start_pause,
        "aligned_start_sentence": aligned_start_sentence,
        "aligned_end_sentence": aligned_end_sentence,
        "aligned_end_pause": aligned_end_pause,
        "retracted_from_continuation": retracted_from_continuation,
        "extended_to_closure": extended_to_closure,
        "starts_with_continuation": starts_with_continuation(segments[start_idx].text),
        "ends_mid_thought": ends_mid_thought(segments[end_idx].text),
        "used_word_timestamps": used_words,
        "short_video_fallback": window.anchor_reason == "short_video_fallback",
        "unverified_timeline_offset": not alignment.offsets_verified,
    }

    return RefinedWindow(
        start_index=start_idx,
        end_index=end_idx,
        start_seconds=final_start,
        end_seconds=final_end,
        text=text,
        anchor_reason=window.anchor_reason,
        boundary_flags=boundary_flags,
        timeline_basis=alignment.timeline_basis,
    )
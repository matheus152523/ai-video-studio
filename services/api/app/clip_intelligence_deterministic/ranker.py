"""Explainable deterministic scoring, category classification, and rationale synthesis.

All scores are calibrated heuristic estimates in [0, 100] derived from
transparent lexical, structural, and temporal boundary features. They do not
represent virality predictions or human-validated editorial quality.
"""

from __future__ import annotations

import math
import re
import statistics
from typing import Sequence

from .boundaries import RefinedWindow
from .contracts import (
    ALLOWED_CATEGORIES,
    ENGINE_VERSION,
    DeterministicClipCandidate,
    NormalizedSegment,
    RankerConfig,
    TemporalAlignmentContext,
)

_WORD_RE = re.compile(r"[^\W_]+", re.UNICODE)

_STOPWORDS = frozenset({
    "a", "as", "o", "os", "um", "uma", "uns", "umas", "de", "do", "da", "dos", "das",
    "em", "no", "na", "nos", "nas", "por", "para", "com", "sem", "sob", "sobre",
    "e", "ou", "mas", "porém", "que", "se", "como", "quando", "onde", "quem", "qual",
    "isso", "isto", "aquilo", "ele", "ela", "eles", "elas", "eu", "tu", "você", "vocês",
    "nós", "meu", "minha", "seu", "sua", "é", "são", "foi", "era", "ser", "estar",
    "ter", "tem", "tinha", "vai", "vou", "vão", "já", "mais", "muito", "bem", "só",
    "também", "até", "aqui", "ali", "lá", "então", "assim", "aí",
    "the", "an", "and", "or", "but", "if", "then", "else", "when", "at", "by", "for",
    "with", "about", "against", "between", "into", "through", "during", "before", "after",
    "to", "from", "up", "down", "in", "out", "on", "off", "over", "under", "again",
    "is", "am", "are", "was", "were", "be", "been", "being", "have", "has", "had",
    "do", "does", "did", "will", "would", "shall", "should", "can", "could", "may",
    "might", "must", "it", "its", "this", "that", "these", "those", "he", "she", "they",
    "we", "you", "i", "me", "my", "your", "his", "her", "their", "our", "of", "as", "so",
    "el", "la", "los", "las", "un", "una", "unos", "unas", "y", "o", "pero", "si",
    "porque", "como", "cuando", "donde", "quien", "cual", "esto", "eso", "aquello",
    "es", "son", "fue", "era", "ser", "estar", "tener", "tiene", "con", "sin", "por",
    "para", "en", "de", "del", "al", "lo", "le", "les", "me", "te", "se", "nos",
})

_FILLER_TOKENS = frozenset({
    "uh", "um", "uhm", "ah", "ehm", "hm", "hmm", "né", "tipo", "assim", "então",
    "like", "basically", "literally", "actually", "you", "know", "well", "este", "pues",
})

_CATEGORY_PATTERNS: dict[str, re.Pattern[str]] = {
    "funny": re.compile(
        r"\b(?:piada|engraçado|rir|risada|gargalhada|humor|comédia|hilário|meme|zoeira|"
        r"funny|hilarious|laugh|joke|comedy|lol|haha|k+</|gracioso|chiste|risa)\b",
        re.IGNORECASE,
    ),
    "emotional": re.compile(
        r"\b(?:emocionante|emoção|chorar|lágrima|saudade|gratidão|orgulho|superação|"
        r"coração|luto|medo|coragem|emotional|tears|cry|heartbreaking|proud|grateful|emoción)\b",
        re.IGNORECASE,
    ),
    "surprising": re.compile(
        r"\b(?:surpresa|surpreendente|inacreditável|absurdo|choque|chocante|nunca\s+imaginei|"
        r"ninguém\s+esperava|reviravolta|revelação|unbelievable|shocking|surprising|plot\s+twist|"
        r"increíble|sorprendente)\b",
        re.IGNORECASE,
    ),
    "informative": re.compile(
        r"\b(?:passo\s+a\s+passo|funciona|arquitetura|algoritmo|dados|pesquisa|estudo|"
        r"exemplo|dica|aprender|explicar|motivo|razão|solução|técnica|método|"
        r"how\s+to|example|research|data|method|framework|explain|step|cómo|datos|método)\b",
        re.IGNORECASE,
    ),
    "reaction": re.compile(
        r"\b(?:nossa|caramba|meu\s+deus|olha\s+isso|não\s+acredito|eita|sério|"
        r"oh\s+my\s+god|no\s+way|look\s+at\s+that|what\s+the|dios\s+mío)\b",
        re.IGNORECASE,
    ),
    "discussion": re.compile(
        r"\b(?:opinião|concordo|discordo|debate|polêmica|ponto\s+de\s+vista|depende|"
        r"por\s+outro\s+lado|argumento|perspective|disagree|agree|debate|opinion|opinión)\b",
        re.IGNORECASE,
    ),
    "story": re.compile(
        r"\b(?:um\s+dia|lembro\s+quando|aconteceu|história|naquela\s+época|quando\s+eu\s+era|"
        r"anos\s+atrás|one\s+day|i\s+remember|happened|story|back\s+when|historia|recuerdo)\b",
        re.IGNORECASE,
    ),
    "gameplay": re.compile(
        r"\b(?:jogo|partida|boss|fase|nível|level|rank|ranked|build|combo|clutch|nerf|buff|"
        r"spawn|fps|gameplay|streamer|speedrun|quest|loot|kill|gg)\b",
        re.IGNORECASE,
    ),
}

_CONTRAST_RE = re.compile(
    r"\b(?:mas|porém|entretanto|contudo|na\s+verdade|o\s+problema\s+é|o\s+segredo|"
    r"pelo\s+contrário|however|actually|the\s+truth\s+is|the\s+problem\s+is|"
    r"sin\s+embargo|en\s+realidad)\b",
    re.IGNORECASE,
)

_NUMBER_RE = re.compile(r"\b\d+(?:[.,]\d+)?%?\b")


def tokenize_words(text: str) -> list[str]:
    return [tok.casefold() for tok in _WORD_RE.findall(text)]


def _robust_z_scores(values: Sequence[float]) -> list[float]:
    """Compute intra-video median/MAD robust z-scores without external libraries."""
    n = len(values)
    if n == 0:
        return []
    if n == 1:
        return [0.0]
    med = statistics.median(values)
    abs_devs = [abs(v - med) for v in values]
    mad = statistics.median(abs_devs)
    scale = 1.4826 * mad
    if scale <= 1e-9:
        stdev = statistics.pstdev(values)
        if stdev <= 1e-9:
            return [0.0] * n
        return [(v - med) / stdev for v in values]
    return [(v - med) / scale for v in values]


def _sigmoid_unit(z: float) -> float:
    clamped = max(-6.0, min(6.0, z))
    return 1.0 / (1.0 + math.exp(-clamped))


def classify_category(text: str) -> str:
    """Deterministically assign one of the 9 allowed ``HighlightCategory`` values."""
    best_cat = "overall"
    best_hits = 0
    for category in ALLOWED_CATEGORIES:
        if category == "overall":
            continue
        pattern = _CATEGORY_PATTERNS[category]
        hits = len(pattern.findall(text))
        if hits > best_hits:
            best_hits = hits
            best_cat = category
    return best_cat


def _compute_speech_rate_comfort(wpm: float, config: RankerConfig) -> float:
    """Configurable pace comfort heuristic in [0, 1]. Not a universal quality metric."""
    if config.ideal_wpm_min <= wpm <= config.ideal_wpm_max:
        return 1.0
    if wpm < config.ideal_wpm_min:
        diff = config.ideal_wpm_min - wpm
    else:
        diff = wpm - config.ideal_wpm_max
    return max(0.0, 1.0 - (diff / config.wpm_tolerance))


def _build_rationale(
    breakdown: dict[str, float],
    flags: dict[str, bool],
    category: str,
    duration_seconds: float,
) -> tuple[str, tuple[str, ...]]:
    """Construct concise Portuguese explanation (5..280 chars) plus detailed internal reasons."""
    reasons: list[str] = []
    if breakdown["narrative_completeness"] >= 0.72:
        reasons.append("Arco narrativo completo com fechamento sintático claro")
    elif flags.get("starts_with_continuation"):
        reasons.append("Início dependente de contexto anterior (penalizado)")

    if breakdown["semantic_density"] >= 0.70:
        reasons.append("Alta densidade informacional e diversidade lexical")

    if breakdown["boundary_quality"] >= 0.75:
        reasons.append("Fronteiras alinhadas a pausas naturais sem corte de frase")

    if breakdown["engagement_cues"] >= 0.65:
        reasons.append("Presença de perguntas, contraste argumentativo ou dados concretos")

    if breakdown["discourse_clarity"] >= 0.72:
        reasons.append("Baixa incidência de hesitações e boa clareza textual")

    if not reasons:
        reasons.append(f"Trecho estruturado de {duration_seconds:.1f}s na categoria {category}")

    summary = f"Estimativa heurística ({category}, {duration_seconds:.0f}s): " + "; ".join(reasons[:2]) + "."
    if len(summary) > 280:
        summary = summary[:277].rstrip() + "..."
    if len(summary) < 5:
        summary = "Estimativa heurística determinística."
    return summary, tuple(reasons)


def score_candidates(
    candidates: Sequence[tuple[RefinedWindow, float]],
    segments: Sequence[NormalizedSegment],
    config: RankerConfig,
    alignment: TemporalAlignmentContext,
) -> list[DeterministicClipCandidate]:
    """Compute normalized sub-scores, weighted heuristic score, and rationales."""
    if not candidates:
        return []

    weights = config.weights.normalized()

    raw_info_densities: list[float] = []
    tokenized_texts: list[list[str]] = []
    for window, _ in candidates:
        tokens = tokenize_words(window.text)
        tokenized_texts.append(tokens)
        if not tokens:
            raw_info_densities.append(0.0)
            continue
        info_tokens = [t for t in tokens if t not in _STOPWORDS and t not in _FILLER_TOKENS and len(t) > 1]
        info_ratio = len(info_tokens) / len(tokens)
        root_ttr = len(set(info_tokens)) / math.sqrt(max(1, len(info_tokens)))
        normalized_ttr = min(1.0, root_ttr / 6.0)
        raw_info_densities.append(0.55 * info_ratio + 0.45 * normalized_ttr)

    density_z = _robust_z_scores(raw_info_densities)

    scored: list[DeterministicClipCandidate] = []
    for idx, (window, duration_fit) in enumerate(candidates):
        tokens = tokenized_texts[idx]
        duration = window.end_seconds - window.start_seconds
        flags = window.boundary_flags

        abs_density = raw_info_densities[idx]
        rel_density = _sigmoid_unit(density_z[idx])
        semantic_density = min(1.0, max(0.0, 0.65 * abs_density + 0.35 * rel_density))

        comp = 0.45
        if flags.get("aligned_start_sentence") or flags.get("aligned_start_pause"):
            comp += 0.15
        if flags.get("retracted_from_continuation"):
            comp += 0.10
        if flags.get("aligned_end_sentence"):
            comp += 0.25
        elif flags.get("aligned_end_pause"):
            comp += 0.12
        if "?" in window.text and any(ch in window.text for ch in ".!"):
            comp += 0.10
        if flags.get("starts_with_continuation"):
            comp -= 0.25
        if flags.get("ends_mid_thought"):
            comp -= 0.25
        narrative_completeness = min(1.0, max(0.0, comp))

        if tokens:
            filler_count = sum(1 for t in tokens if t in _FILLER_TOKENS)
            non_filler_ratio = max(0.0, 1.0 - (filler_count / len(tokens)) * 2.5)
        else:
            non_filler_ratio = 0.0

        logprobs = [
            segments[s_i].avg_logprob
            for s_i in range(window.start_index, window.end_index + 1)
            if segments[s_i].avg_logprob is not None
        ]
        if logprobs:
            mean_lp = sum(logprobs) / len(logprobs)
            asr_conf = min(1.0, max(0.0, (mean_lp + 1.5) / 1.4))
            base_clarity = 0.65 * non_filler_ratio + 0.35 * asr_conf
        else:
            base_clarity = non_filler_ratio

        if config.enable_speech_rate_heuristic and duration > 0.0:
            wpm = (len(tokens) / duration) * 60.0
            pace_score = _compute_speech_rate_comfort(wpm, config)
            discourse_clarity = 0.70 * base_clarity + 0.30 * pace_score
        else:
            discourse_clarity = base_clarity
        discourse_clarity = min(1.0, max(0.0, discourse_clarity))

        b_score = 0.20
        if flags.get("aligned_start_pause"):
            b_score += 0.25
        if flags.get("aligned_start_sentence"):
            b_score += 0.15
        if flags.get("aligned_end_sentence"):
            b_score += 0.25
        if flags.get("aligned_end_pause"):
            b_score += 0.15
        if flags.get("starts_with_continuation"):
            b_score -= 0.20
        if flags.get("ends_mid_thought"):
            b_score -= 0.20
        boundary_quality = min(1.0, max(0.0, b_score))

        cues = 0.15
        q_count = window.text.count("?")
        excl_count = window.text.count("!")
        contrast_hits = len(_CONTRAST_RE.findall(window.text))
        number_hits = len(_NUMBER_RE.findall(window.text))
        cues += min(0.30, q_count * 0.15)
        cues += min(0.20, excl_count * 0.10)
        cues += min(0.25, contrast_hits * 0.125)
        cues += min(0.15, number_hits * 0.075)
        engagement_cues = min(1.0, max(0.0, cues))

        breakdown = {
            "semantic_density": round(semantic_density, 4),
            "narrative_completeness": round(narrative_completeness, 4),
            "discourse_clarity": round(discourse_clarity, 4),
            "boundary_quality": round(boundary_quality, 4),
            "engagement_cues": round(engagement_cues, 4),
            "duration_fit": round(duration_fit, 4),
        }

        raw_score = (
            weights.semantic_density * semantic_density
            + weights.narrative_completeness * narrative_completeness
            + weights.discourse_clarity * discourse_clarity
            + weights.boundary_quality * boundary_quality
            + weights.engagement_cues * engagement_cues
            + weights.duration_fit * duration_fit
        )
        raw_score = min(1.0, max(0.0, raw_score))
        int_score = int(round(raw_score * 100.0))

        category = classify_category(window.text)
        rationale, reasons = _build_rationale(breakdown, flags, category, duration)

        scored.append(
            DeterministicClipCandidate(
                start_index=window.start_index,
                end_index=window.end_index,
                start_seconds=window.start_seconds,
                end_seconds=window.end_seconds,
                duration_seconds=duration,
                text=window.text,
                category=category,
                score=int_score,
                raw_score=raw_score,
                rationale=rationale,
                signal_breakdown=breakdown,
                reasons=reasons,
                boundary_flags=dict(flags),
                timeline_basis=alignment.timeline_basis,
                engine_version=ENGINE_VERSION,
            )
        )

    scored.sort(
        key=lambda c: (
            -c.score,
            -round(c.raw_score, 6),
            -c.signal_breakdown["boundary_quality"],
            round(c.start_seconds, 4),
            round(c.end_seconds, 4),
        )
    )
    return scored
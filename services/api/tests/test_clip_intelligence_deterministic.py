"""Comprehensive test suite for independent deterministic clip intelligence (Issue #8)."""

from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from app.clip_evaluation import temporal_iou
from app.media_timeline import TimelineAlignment
from app.clip_intelligence_deterministic import (
    ENGINE_VERSION,
    DeterministicClipCancelled,
    DeterministicClipConfigError,
    DeterministicClipInputError,
    RankerConfig,
    ScoringWeights,
    TemporalAlignmentContext,
    build_local_highlights_read,
    compare_rankers_on_cases,
    suggest_deterministic_candidates,
    suggest_deterministic_highlights,
)
from app.clip_intelligence_deterministic.contracts import DeterministicClipCandidate
from app.clip_intelligence_deterministic.deduplicator import (
    compute_lexical_similarity,
    compute_shorter_overlap_ratio,
    deduplicate_and_select,
)
from app.local_ai import ENGINE_VERSION as BASELINE_VERSION
from app.local_ai import LocalModel, suggest_highlights
from app.schemas import LocalHighlight, LocalHighlightsRead, TranscriptSegment, TranscriptWord


def _make_sample_podcast_segments() -> list[dict]:
    return [
        {
            "start": 0.0,
            "end": 5.0,
            "text": "Olá pessoal, sejam bem-vindos ao episódio de hoje.",
            "words": [
                {"start": 0.0, "end": 0.6, "text": "Olá"},
                {"start": 0.6, "end": 1.4, "text": "pessoal,"},
                {"start": 1.5, "end": 2.5, "text": "sejam"},
                {"start": 2.5, "end": 3.5, "text": "bem-vindos"},
                {"start": 3.6, "end": 5.0, "text": "hoje."},
            ],
        },
        {
            "start": 6.0,
            "end": 12.0,
            "text": "Você já se perguntou por que tantos projetos de software atrasam?",
        },
        {
            "start": 12.2,
            "end": 20.0,
            "text": "O problema é que as equipes começam a codificar antes de validar os contratos de dados.",
        },
        {
            "start": 20.3,
            "end": 28.0,
            "text": "Por isso que a arquitetura modular com testes determinísticos economiza semanas de retrabalho!",
        },
        {
            "start": 30.0,
            "end": 38.0,
            "text": "Vamos agora comentar sobre o clima desta semana na cidade.",
        },
        {
            "start": 38.5,
            "end": 46.0,
            "text": "Parece que vai chover bastante durante a tarde.",
        },
        {
            "start": 48.0,
            "end": 55.0,
            "text": "Na verdade, existe uma segunda técnica essencial para escalar sistemas locais.",
        },
        {
            "start": 55.3,
            "end": 63.0,
            "text": "Quando você limita a geração de candidatos com complexidade linear, o processamento roda em milissegundos.",
        },
        {
            "start": 63.2,
            "end": 71.0,
            "text": "Esse resultado garante previsibilidade mesmo em podcasts de três horas.",
        },
    ]


class TestClipIntelligenceDeterministic(unittest.TestCase):
    def test_invalid_inputs_and_configs(self) -> None:
        with self.assertRaises(DeterministicClipInputError):
            suggest_deterministic_highlights([])

        with self.assertRaises(DeterministicClipInputError):
            suggest_deterministic_highlights("not a list")  # type: ignore[arg-type]

        with self.assertRaises(DeterministicClipInputError):
            suggest_deterministic_highlights([{"start": 5.0, "end": 4.0, "text": "invalid"}])

        with self.assertRaises(DeterministicClipInputError):
            suggest_deterministic_highlights([{"start": -1.0, "end": 2.0, "text": "negative"}])

        with self.assertRaises(DeterministicClipInputError):
            suggest_deterministic_highlights([{"start": float("nan"), "end": 2.0, "text": "nan"}])

        with self.assertRaises(DeterministicClipInputError):
            suggest_deterministic_highlights(
                [
                    {"start": 10.0, "end": 12.0, "text": "second"},
                    {"start": 5.0, "end": 8.0, "text": "out of order"},
                ]
            )

        with self.assertRaises(DeterministicClipInputError):
            suggest_deterministic_highlights(
                [
                    {
                        "start": 0.0,
                        "end": 4.0,
                        "text": "bad word",
                        "words": [{"start": 2.0, "end": 1.0, "text": "bad"}],
                    }
                ]
            )

        with self.assertRaises(DeterministicClipInputError):
            suggest_deterministic_highlights(
                [
                    {
                        "start": 0.0,
                        "end": 4.0,
                        "text": "word outside segment",
                        "words": [{"start": 3.0, "end": 5.0, "text": "outside"}],
                    }
                ]
            )

        with self.assertRaises(DeterministicClipInputError):
            suggest_deterministic_highlights(
                [
                    {
                        "start": 0.0,
                        "end": 4.0,
                        "text": "words out of order",
                        "words": [
                            {"start": 1.0, "end": 2.0, "text": "first"},
                            {"start": 0.5, "end": 1.5, "text": "second"},
                        ],
                    }
                ]
            )

        with self.assertRaises(DeterministicClipConfigError):
            ScoringWeights(semantic_density=-0.1)

        with self.assertRaises(DeterministicClipConfigError):
            ScoringWeights(
                semantic_density=0.0,
                narrative_completeness=0.0,
                discourse_clarity=0.0,
                boundary_quality=0.0,
                engagement_cues=0.0,
                duration_fit=0.0,
            )

        with self.assertRaises(DeterministicClipConfigError):
            ScoringWeights(semantic_density=True)  # type: ignore[arg-type]

        with self.assertRaises(DeterministicClipConfigError):
            RankerConfig(min_duration_seconds=30.0, target_duration_seconds=20.0, max_duration_seconds=40.0)

        with self.assertRaises(DeterministicClipConfigError):
            RankerConfig(max_duration_seconds=301.0)

        with self.assertRaises(DeterministicClipConfigError):
            RankerConfig(max_temporal_iou=0.0)

        with self.assertRaises(DeterministicClipConfigError):
            RankerConfig(max_shorter_overlap=1.2)

    def test_unverified_temporal_offsets_never_assumed_zero(self) -> None:
        default_align = TemporalAlignmentContext()
        self.assertIsNone(default_align.transcript_offset_seconds)
        self.assertIsNone(default_align.audio_offset_seconds)
        self.assertIsNone(default_align.video_offset_seconds)
        self.assertFalse(default_align.offsets_verified)
        self.assertIsNone(default_align.align_external_timestamp(10.0, "audio"))
        self.assertIsNone(default_align.align_external_timestamp(10.0, "video"))

        with self.assertRaises(DeterministicClipConfigError):
            TemporalAlignmentContext(offsets_verified=True, transcript_offset_seconds=None)

        segments = _make_sample_podcast_segments()
        candidates, diagnostics = suggest_deterministic_candidates(
            segments,
            alignment=default_align,
            external_audio_events=[{"start_seconds": 12.0, "end_seconds": 15.0, "rms_dbfs": -12.0}],
        )
        self.assertTrue(diagnostics["unverified_cross_modal_offsets_skipped"])
        self.assertTrue(all(c.boundary_flags["unverified_timeline_offset"] for c in candidates))

        verified_align = TemporalAlignmentContext(
            timeline_basis="transcript_local_seconds",
            transcript_offset_seconds=1.5,
            audio_offset_seconds=2.0,
            offsets_verified=True,
        )
        canonical = TimelineAlignment(
            transcript_offset_seconds=1.5,
            audio_offset_seconds=2.0,
        )
        player_time = canonical.to_media_time(10.0, "audio")
        self.assertAlmostEqual(
            verified_align.align_external_timestamp(10.0, "audio") or 0.0,
            canonical.from_media_time(player_time, "transcript"),
        )
        self.assertAlmostEqual(
            verified_align.align_external_timestamp(10.0, "audio") or 0.0,
            10.5,
        )

        negative_align = TemporalAlignmentContext(
            transcript_offset_seconds=1.5,
            video_offset_seconds=-0.25,
            offsets_verified=True,
        )
        self.assertAlmostEqual(
            negative_align.align_external_timestamp(10.0, "video") or 0.0,
            8.25,
        )

    def test_strict_determinism_and_cancellation(self) -> None:
        segments = _make_sample_podcast_segments()
        cfg = RankerConfig(min_duration_seconds=12.0, target_duration_seconds=22.0, max_duration_seconds=35.0)

        run_1 = suggest_deterministic_highlights(segments, config=cfg, return_explainable=True)
        run_2 = suggest_deterministic_highlights(segments, config=cfg, return_explainable=True)
        self.assertEqual(run_1, run_2)
        self.assertGreaterEqual(len(run_1), 1)

        with self.assertRaises(DeterministicClipCancelled):
            suggest_deterministic_highlights(
                segments,
                config=cfg,
                on_progress=lambda pct: pct >= 40.0,
            )

    def test_duration_constraints_and_short_video_fallback(self) -> None:
        short_segments = [
            {"start": 0.0, "end": 4.0, "text": "Um clipe muito curto e direto."},
            {"start": 4.2, "end": 8.0, "text": "Explicando uma ideia completa em oito segundos."},
        ]
        strict_cfg = RankerConfig(
            min_duration_seconds=15.0,
            target_duration_seconds=25.0,
            max_duration_seconds=45.0,
            allow_short_video_fallback=False,
        )
        self.assertEqual(suggest_deterministic_highlights(short_segments, config=strict_cfg), [])

        fallback_cfg = RankerConfig(
            min_duration_seconds=15.0,
            target_duration_seconds=25.0,
            max_duration_seconds=45.0,
            allow_short_video_fallback=True,
        )
        fallback_cands, _ = suggest_deterministic_candidates(short_segments, config=fallback_cfg)
        self.assertEqual(len(fallback_cands), 1)
        self.assertTrue(fallback_cands[0].boundary_flags["short_video_fallback"])

        segments = _make_sample_podcast_segments()
        bounded_cfg = RankerConfig(
            min_duration_seconds=14.0,
            target_duration_seconds=20.0,
            max_duration_seconds=25.0,
        )
        bounded_cands, _ = suggest_deterministic_candidates(segments, config=bounded_cfg)
        for cand in bounded_cands:
            self.assertGreaterEqual(cand.duration_seconds, bounded_cfg.min_duration_seconds)
            self.assertLessEqual(cand.duration_seconds, bounded_cfg.max_duration_seconds)

    def test_narrative_boundaries_retract_anaphora_and_extend_closure(self) -> None:
        segments = [
            {"start": 0.0, "end": 6.0, "text": "Muitos criadores ignoram a estrutura do áudio."},
            {"start": 6.2, "end": 13.0, "text": "Por isso que o público abandona o vídeo nos primeiros segundos."},
            {"start": 13.2, "end": 19.0, "text": "Mas quando você organiza a premissa e a conclusão porque"},
            {"start": 19.1, "end": 25.0, "text": "a retenção melhora naturalmente sem truques artificiais."},
        ]
        cfg = RankerConfig(
            min_duration_seconds=10.0,
            target_duration_seconds=18.0,
            max_duration_seconds=28.0,
            max_clips=3,
        )
        cands, _ = suggest_deterministic_candidates(segments, config=cfg)
        self.assertGreaterEqual(len(cands), 1)
        top = cands[0]
        self.assertEqual(top.start_index, 0)
        self.assertEqual(top.end_index, 3)
        self.assertTrue(top.boundary_flags["aligned_end_sentence"])
        self.assertFalse(top.boundary_flags["ends_mid_thought"])

    def test_combined_deduplication_tiou_shorter_overlap_and_lexical(self) -> None:
        segments = [
            {"start": 0.0, "end": 10.0, "text": "A engenharia determinística garante reprodutibilidade total em pipelines locais."},
            {"start": 10.2, "end": 20.0, "text": "Cada etapa valida contratos de entrada e evita cortes no meio das frases."},
            {"start": 20.2, "end": 30.0, "text": "Assim o criador revisa sugestões confiáveis sem depender de servidores externos."},
            {"start": 30.2, "end": 40.0, "text": "Isso reduz falhas de memória em computadores intermediários com seis gigabytes."},
            {"start": 50.0, "end": 60.0, "text": "A engenharia determinística garante reprodutibilidade total em pipelines locais."},
            {"start": 60.2, "end": 70.0, "text": "Cada etapa valida contratos de entrada e evita cortes no meio das frases."},
            {"start": 70.4, "end": 80.0, "text": "Assim o criador revisa sugestões confiáveis sem depender de servidores externos."},
        ]
        cfg = RankerConfig(
            min_duration_seconds=15.0,
            target_duration_seconds=25.0,
            max_duration_seconds=42.0,
            max_clips=5,
            max_temporal_iou=0.35,
            max_shorter_overlap=0.60,
            hard_lexical_duplicate_threshold=0.88,
        )
        cands, _ = suggest_deterministic_candidates(segments, config=cfg)
        for i in range(len(cands)):
            for j in range(i + 1, len(cands)):
                left = {"start_seconds": cands[i].start_seconds, "end_seconds": cands[i].end_seconds}
                right = {"start_seconds": cands[j].start_seconds, "end_seconds": cands[j].end_seconds}
                self.assertLessEqual(temporal_iou(left, right), cfg.max_temporal_iou)
                self.assertLessEqual(compute_shorter_overlap_ratio(left, right), cfg.max_shorter_overlap)
                self.assertLess(
                    compute_lexical_similarity(cands[i].text, cands[j].text),
                    cfg.hard_lexical_duplicate_threshold,
                )

    def test_nested_subclip_rejected_by_shorter_overlap_despite_low_tiou(self) -> None:
        outer = DeterministicClipCandidate(
            start_index=0,
            end_index=9,
            start_seconds=0.0,
            end_seconds=60.0,
            duration_seconds=60.0,
            text="Explicação completa sobre arquitetura local determinística e contratos de dados.",
            category="informative",
            score=90,
            raw_score=0.90,
            rationale="Estimativa heurística: arco completo.",
            signal_breakdown={"boundary_quality": 0.9},
            reasons=("Arco completo",),
        )
        nested = DeterministicClipCandidate(
            start_index=2,
            end_index=4,
            start_seconds=10.0,
            end_seconds=25.0,
            duration_seconds=15.0,
            text="Trecho interno falando sobre contratos específicos.",
            category="informative",
            score=85,
            raw_score=0.85,
            rationale="Estimativa heurística: trecho interno.",
            signal_breakdown={"boundary_quality": 0.8},
            reasons=("Trecho interno",),
        )
        cfg = RankerConfig(max_temporal_iou=0.35, max_shorter_overlap=0.60, max_clips=5)
        selected = deduplicate_and_select([outer, nested], cfg)
        self.assertEqual(len(selected), 1)
        self.assertEqual(selected[0].start_seconds, 0.0)
        self.assertEqual(selected[0].end_seconds, 60.0)

    def test_moderate_lexical_similarity_sets_duplicate_of_start_seconds(self) -> None:
        c1 = DeterministicClipCandidate(
            start_index=0,
            end_index=3,
            start_seconds=0.0,
            end_seconds=25.0,
            duration_seconds=25.0,
            text="arquitetura modular determinística garante reprodutibilidade completa em pipelines locais auditáveis",
            category="informative",
            score=88,
            raw_score=0.88,
            rationale="Estimativa heurística: densidade alta.",
            signal_breakdown={"boundary_quality": 0.9},
            reasons=("Densidade alta",),
        )
        c2 = DeterministicClipCandidate(
            start_index=10,
            end_index=13,
            start_seconds=120.0,
            end_seconds=145.0,
            duration_seconds=25.0,
            text="arquitetura modular determinística garante reprodutibilidade completa em pipelines locais modernos",
            category="informative",
            score=82,
            raw_score=0.82,
            rationale="Estimativa heurística: densidade moderada.",
            signal_breakdown={"boundary_quality": 0.85},
            reasons=("Densidade moderada",),
        )
        cfg = RankerConfig(
            max_temporal_iou=0.35,
            max_shorter_overlap=0.60,
            lexical_duplicate_threshold=0.75,
            hard_lexical_duplicate_threshold=0.90,
            max_clips=5,
        )
        selected = deduplicate_and_select([c1, c2], cfg)
        self.assertEqual(len(selected), 2)
        self.assertIsNone(selected[0].duplicate_of_start_seconds)
        self.assertEqual(selected[1].duplicate_of_start_seconds, 0.0)

    def test_word_level_bounds_and_safe_roll_margins(self) -> None:
        segments = [
            {
                "start": 10.0,
                "end": 18.0,
                "text": "Primeira frase completa com palavras.",
                "words": [
                    {"start": 10.2, "end": 11.5, "text": "Primeira"},
                    {"start": 11.6, "end": 13.0, "text": "frase"},
                    {"start": 13.1, "end": 15.0, "text": "completa"},
                    {"start": 15.1, "end": 16.5, "text": "com"},
                    {"start": 16.6, "end": 17.8, "text": "palavras."},
                ],
            },
            {
                "start": 18.4,
                "end": 26.0,
                "text": "Segunda frase completa encerrando o raciocínio!",
                "words": [
                    {"start": 18.5, "end": 20.0, "text": "Segunda"},
                    {"start": 20.1, "end": 21.5, "text": "frase"},
                    {"start": 21.6, "end": 23.5, "text": "completa"},
                    {"start": 23.6, "end": 25.8, "text": "raciocínio!"},
                ],
            },
        ]
        cfg = RankerConfig(
            min_duration_seconds=12.0,
            target_duration_seconds=16.0,
            max_duration_seconds=25.0,
            pre_roll_seconds=0.25,
            post_roll_seconds=0.30,
        )
        cands, _ = suggest_deterministic_candidates(segments, config=cfg)
        self.assertEqual(len(cands), 1)
        self.assertTrue(cands[0].boundary_flags["used_word_timestamps"])
        self.assertAlmostEqual(cands[0].start_seconds, 9.95, places=4)
        self.assertAlmostEqual(cands[0].end_seconds, 26.10, places=4)

    def test_configurable_weights_and_speech_rate_heuristic(self) -> None:
        slow_segments = [
            {
                "start": 0.0,
                "end": 20.0,
                "text": "Arquitetura modular determinística garante estabilidade operacional completa.",
            }
        ]
        cfg_wpm_on = RankerConfig(
            min_duration_seconds=15.0,
            target_duration_seconds=20.0,
            max_duration_seconds=30.0,
            enable_speech_rate_heuristic=True,
        )
        cfg_wpm_off = RankerConfig(
            min_duration_seconds=15.0,
            target_duration_seconds=20.0,
            max_duration_seconds=30.0,
            enable_speech_rate_heuristic=False,
        )
        cands_on, _ = suggest_deterministic_candidates(slow_segments, config=cfg_wpm_on)
        cands_off, _ = suggest_deterministic_candidates(slow_segments, config=cfg_wpm_off)
        self.assertGreater(
            cands_off[0].signal_breakdown["discourse_clarity"],
            cands_on[0].signal_breakdown["discourse_clarity"],
        )

        segments = _make_sample_podcast_segments()
        w_engage = ScoringWeights(
            semantic_density=0.05,
            narrative_completeness=0.05,
            discourse_clarity=0.05,
            boundary_quality=0.05,
            engagement_cues=0.75,
            duration_fit=0.05,
        )
        cands_custom, _ = suggest_deterministic_candidates(
            segments,
            config=RankerConfig(
                min_duration_seconds=12.0,
                target_duration_seconds=22.0,
                max_duration_seconds=35.0,
                weights=w_engage,
            ),
        )
        self.assertGreaterEqual(len(cands_custom), 1)

    def test_pydantic_schema_compatibility_and_baseline_comparison(self) -> None:
        pydantic_segments = [
            TranscriptSegment(
                start=s["start"],
                end=s["end"],
                text=s["text"],
                words=[TranscriptWord(**w) for w in s.get("words", [])],
            )
            for s in _make_sample_podcast_segments()
        ]
        read_model = build_local_highlights_read(
            "trans-001",
            pydantic_segments,
            config=RankerConfig(min_duration_seconds=12.0, target_duration_seconds=22.0, max_duration_seconds=35.0),
        )
        self.assertIsInstance(read_model, LocalHighlightsRead)
        self.assertEqual(read_model.model_name, ENGINE_VERSION)
        self.assertGreaterEqual(len(read_model.highlights), 1)
        for hl in read_model.highlights:
            self.assertIsInstance(hl, LocalHighlight)
            self.assertGreaterEqual(len(hl.rationale), 5)
            self.assertLessEqual(len(hl.rationale), 280)

        raw_segments = _make_sample_podcast_segments()
        dummy_model = LocalModel(name="offline-stub:latest", digest="sha256:0000")
        baseline_response = {
            "message": {
                "content": json.dumps(
                    {
                        "highlights": [
                            {
                                "start_index": 1,
                                "end_index": 2,
                                "category": "informative",
                                "score": 75,
                                "rationale": "Fixture determinística para o ranking legado.",
                            }
                        ]
                    }
                )
            }
        }
        # Exercise the real context-ranker-v1 validation/ranking code without
        # requiring a running Ollama service in CI.
        with patch("app.local_ai._request_json", return_value=baseline_response):
            report = compare_rankers_on_cases(
                [
                    {
                        "id": "synthetic-podcast-01",
                        "segments": raw_segments,
                        "relevant_intervals": [
                            {"start_seconds": 6.0, "end_seconds": 28.0},
                            {"start_seconds": 48.0, "end_seconds": 71.0},
                        ],
                    }
                ],
                config=RankerConfig(min_duration_seconds=12.0, target_duration_seconds=22.0, max_duration_seconds=35.0),
                baseline_fn=lambda segs: suggest_highlights(segs, dummy_model),
                baseline_label=BASELINE_VERSION,
            )
        self.assertEqual(report["deterministic_engine"], ENGINE_VERSION)
        self.assertEqual(report["baseline_engine"], BASELINE_VERSION)
        self.assertIn("editorial_validation_disclaimer", report)
        case_res = report["cases"][0]
        self.assertLessEqual(case_res["deterministic"]["structural_metrics"]["max_pairwise_tiou"], 0.35)

    def test_long_transcript_bounded_complexity(self) -> None:
        long_segments = []
        t = 0.0
        for i in range(1500):
            dur = 5.5
            punct = "." if i % 3 == 2 else ""
            prefix = "Por que " if i % 15 == 0 else ""
            long_segments.append(
                {
                    "start": round(t, 2),
                    "end": round(t + dur, 2),
                    "text": f"{prefix}Segmento técnico número {i} explicando processamento local determinístico{punct}",
                }
            )
            t += dur + (0.6 if i % 4 == 3 else 0.1)

        cfg = RankerConfig(
            min_duration_seconds=15.0,
            target_duration_seconds=30.0,
            max_duration_seconds=60.0,
            max_candidate_windows=600,
            max_clips=5,
        )
        cands, diag = suggest_deterministic_candidates(long_segments, config=cfg)
        self.assertEqual(len(cands), 5)
        self.assertLessEqual(diag["windows_after_cap"], 600)
        self.assertGreater(diag["raw_windows_generated"], diag["windows_after_cap"])

        with self.assertRaises(DeterministicClipInputError):
            suggest_deterministic_highlights(long_segments + long_segments + long_segments + long_segments[:501])

    def test_accepts_zero_duration_word_timestamps(self) -> None:
        segments = _make_sample_podcast_segments()
        segments[0] = {
            "start": 0.0,
            "end": 5.0,
            "text": "Olá pessoal, sejam bem-vindos ao episódio de hoje.",
            "words": [
                {"start": 0.0, "end": 0.68, "text": "Olá"},
                {"start": 0.68, "end": 0.68, "text": "pessoal,"},
                {"start": 0.68, "end": 0.68, "text": "sejam"},
                {"start": 0.68, "end": 1.5, "text": "bem-vindos"},
                {"start": 5.0, "end": 5.04, "text": "hoje."},
            ],
        }
        candidates = suggest_deterministic_highlights(
            segments,
            config=RankerConfig(min_duration_seconds=12.0, target_duration_seconds=22.0, max_duration_seconds=35.0),
        )
        self.assertGreaterEqual(len(candidates), 1)
        with self.assertRaises(DeterministicClipInputError):
            suggest_deterministic_highlights(
                [{"start": 0.0, "end": 4.0, "text": "bad", "words": [{"start": 1.0, "end": 0.9, "text": "bad"}]}]
            )


if __name__ == "__main__":
    unittest.main()


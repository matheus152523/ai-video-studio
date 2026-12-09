# Persisted ASR evidence — contract v1

## Purpose and scope

This document defines how the local API preserves decoder evidence from the
Faster Whisper version pinned in `services/api/uv.lock` (**1.2.1**). It does not
score, suppress, or re-rank clips. Decoder values are raw signals, not calibrated
probabilities that the transcript is correct.

The implementation captures fields exposed by the pinned
[Faster Whisper `v1.2.1` transcription implementation](https://github.com/SYSTRAN/faster-whisper/blob/v1.2.1/faster_whisper/transcribe.py):
segment `avg_logprob`, `no_speech_prob`, `compression_ratio`, and `temperature`;
word `probability`; detected `language` and `language_probability`; and segment and
word timestamps. Missing attributes are omitted, explicit `null` is retained, and
numeric zero remains `0.0`.

## Contract and storage

`transcriptions.asr_metadata_json` is a nullable JSON column added by an additive
SQLite migration. The value is an envelope with `schema_version: 1`, provider and
runtime version, model identity, effective decode parameters, timestamp domain,
language evidence, and an ordered metadata record for each segment. Each segment
record binds its evidence to `source_text_sha256` and records exact raw timestamps
and available signals. Word evidence is keyed by word index and retains raw times
and the optional decoder probability. The existing transcript `segments_json`
shape and contents stay unchanged when ASR metadata is first saved.

The separate nullable column is intentional: the current segment JSON is also used
for transcript-derived cache fingerprints. Putting provenance in that JSON would
change those fingerprints for the same transcript text and repeat model parameters
for every segment. The additive column leaves old rows as `NULL`, avoids rewriting
projects, and keeps transcript-level provenance in one place. Exact raw decoder
times and signals are stored in the metadata envelope; the existing text and
millisecond-rounded player times remain in their existing column for compatibility.

Example (illustrative only):

```json
{
  "schema_version": 1,
  "provider": "faster-whisper",
  "provider_version": "1.2.1",
  "model": {
    "identifier": "small-local",
    "version": null,
    "revision": null,
    "asset_state_sha256": null
  },
  "model_load_parameters": {
    "device": "cpu",
    "compute_type": "int8",
    "cpu_threads": 8,
    "num_workers": 1,
    "local_files_only": true
  },
  "decode_parameters": {
    "beam_size": 5,
    "vad_filter": true,
    "word_timestamps": true
  },
  "timestamp_domain": "transcription_audio_relative_seconds",
  "language": "en",
  "language_probability": 0.0,
  "segments": [
    {
      "schema_version": 1,
      "source_text_sha256": "<64 lowercase hex characters>",
      "timestamp_domain": "transcription_audio_relative_seconds",
      "raw_timing": {"start_seconds": 0.123456, "end_seconds": 1.234567},
      "signals": {
        "avg_logprob": -0.18,
        "no_speech_prob": null,
        "compression_ratio": 1.15,
        "temperature": 0.0
      },
      "word_evidence": [
        {
          "index": 0,
          "raw_timing": {"start_seconds": 0.123456, "end_seconds": 0.44},
          "probability": 0.0
        }
      ]
    }
  ]
}
```

The model identifier is the configured local directory name. The local model
directory does not expose a dependable model revision, so `version` and `revision`
remain `null` unless a future model source can verify them. `asset_state_sha256`,
when present, hashes a small manifest of model asset names, sizes, and modification
times; it is **not** a digest of model weights. Absolute paths and media content are
never stored in this contract. Effective decode parameters are captured from the
installed method signature plus the application-supplied values; the audio input
object itself is excluded.
`model_load_parameters` also records the actual CPU/INT8/local-only settings and
bounded thread count used to construct the cached model.

## Field semantics and validation

| Field | Meaning and units | Accepted values and limits |
| --- | --- | --- |
| `avg_logprob` | Average decoder token log probability for a segment; dimensionless | Finite number `<= 0`, or explicit `null`; not a correctness probability |
| `no_speech_prob` | Decoder's no-speech output for the segment | Finite `[0, 1]`, or `null`; not calibrated against this project's media |
| `compression_ratio` | Text compression ratio used by the decoder's repetition heuristic | Finite and `>= 0`, or `null`; no correctness interpretation or fixed upper bound |
| `temperature` | Decoding temperature selected for this segment | Finite `[0, 1]`, or `null` under the pinned default fallback schedule |
| `language` | Language code returned by transcription info | String, `null`, or absent when the implementation does not provide it |
| `language_probability` | Decoder language-identification score | Finite `[0, 1]`, `null`, or absent; not calibrated language correctness |
| word `probability` | Decoder probability exposed for a word | Finite `[0, 1]`, `null`, or absent; not calibrated word correctness |
| segment/word timestamps | Seconds from the audio passed to Faster Whisper | Finite, non-negative values with `end >= start`; zero-length intervals are retained |

Boolean values are not numbers for this contract. NaN, positive or negative
infinity, wrong types, unsupported ranges, reversed intervals, invalid digests,
duplicate/non-contiguous word indices, or segment-count mismatches are rejected.
JSON is serialized with non-finite values disabled. A failed or cancelled
transcription does not persist partial evidence.

## Time domain and editor alignment

FFmpeg extracts the first audio stream, converts it to mono 16 kHz PCM, and applies
`asetpts=PTS-STARTPTS`. Faster Whisper timestamps therefore identify positions in
the extracted audio timeline, named
`transcription_audio_relative_seconds`. Raw decoder times remain in the metadata;
the existing transcript segment times remain at their current millisecond
precision. Neither value is silently relabeled as player time. The response keeps
the existing `timeline_alignment`; consumers may convert to
`player_presentation_seconds` only through its verified transcript offset. An
unknown offset stays unknown.

## Text editing, history, and backups

The source text digest binds decoder evidence to the original recognized text. A
manual text edit does not rewrite the ASR envelope or move its evidence to the
edited text. The API marks `text_matches_source: false`, returns no stale word
timestamps for the edited text, and retains the original word data under
`source_words` in the metadata envelope. Undoing to the exact source text marks the
association as matching again but keeps the active word list empty, preserving the
existing edit-history/ranker behavior; redo keeps the same source evidence. Old
transcripts with no metadata remain valid and return `null` metadata.

Project backups include the optional envelope and restore validates it before
inserting it. Older format-version-1 backups without the field restore with a null
metadata column. SQLite migration is additive; no existing transcript rows are
rewritten. Cache keys and cache versions are unchanged. Metadata is not added to
`segments_json`, and the ranker continues receiving the same segment fields as
before.

## Storage and memory considerations

Storage grows linearly with segment and word counts. The envelope adds shared model
and decoder parameters once per transcript, a short signal map and exact timing per
segment, and indexed timing/probability entries per word. It does not copy media or
absolute paths. During transcription, the existing segment list and a parallel
evidence list are in memory until the task succeeds; this is O(segments + words),
with word evidence retaining a few scalar values per word. No performance benchmark
or real-media storage measurement is claimed here. One synthetic serialization
with one segment and 1,000 generated words occupied 96,537 UTF-8 JSON bytes; this
illustrates linear growth, not a real-media benchmark or a universal per-word size.
Peak Python memory was not measured. Measure representative transcripts before
setting any product limit.

## Reproduction and next phase

`services/api/tests/test_asr_metadata.py` uses synthetic Python objects, a temporary
SQLite database, and synthetic project files. It tests capture, range checks,
missing/null/zero values, API persistence, edits, undo/redo, backups, old projects,
and migration. It does not download a model or measure recognition quality.

Future reliability experiments may use these fields as separate, explainable
signals after evaluation against authorized human-reviewed data. They must not be
described as calibrated confidence without calibration evidence, and this contract
does not change `context-ranker-v1`, the deterministic ranker, or their scores.

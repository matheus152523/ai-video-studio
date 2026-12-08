# Clip intelligence API

The existing local highlight endpoint uses the deterministic CPU ranker by default. It does not require Ollama.

## Generate suggestions

`POST /api/v1/transcriptions/{transcription_id}/highlights`

Optional query parameter:

- `ranker=deterministic` (default): offline deterministic ranker.
- `ranker=legacy`: existing `context-ranker-v1`; requires the configured local Ollama model.

The response remains the existing `TaskRead` with HTTP 202. Poll `GET /api/v1/tasks/{task_id}` until completed, then read the suggestions.

## Read suggestions

`GET /api/v1/transcriptions/{transcription_id}/highlights`

Accepts the same optional `ranker` query parameter. Without an explicit `ranker=legacy`, the endpoint prefers deterministic results and can return a saved legacy result for an older project until deterministic results have been generated.

The response remains `LocalHighlightsRead` and now includes `ranker` (`deterministic` or `legacy`) alongside `model_name`, so cached legacy results are never mislabeled when the default endpoint falls back to an existing legacy cache entry. Clients can pass `ranker=legacy` to request that cache explicitly. Its `timestamp_basis` is `player_presentation_seconds` when the measured transcript offset is known; otherwise existing stored results remain in `transcript_local_seconds`. New generation requires a measured transcript-to-player offset and a valid probed media duration. If either is unavailable, generation returns HTTP 409 so the client does not seek or export using guessed timing. Invalid, empty, reversed, non-finite, or fully out-of-media cached intervals are omitted from the response.

Suggestions are clipped against the physical media duration after converting through `TimelineAlignment`. Returned start/end times are in the player domain when alignment is available. The established clip creation endpoint remains responsible for rendering MP4 and independently rejects intervals that exceed the source duration.

## Compatibility

No existing response fields were removed. Existing projects retain saved legacy results and may request `ranker=legacy`; doing so requires the local Ollama service and its configured model. New/default requests need no model server. No hosted service or paid dependency is used.

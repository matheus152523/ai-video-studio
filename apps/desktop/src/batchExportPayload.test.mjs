import assert from "node:assert/strict";
import test from "node:test";
import { buildClipExportPayload, formatBatchRefreshError } from "./batchExportPayload.mjs";

test("batch export keeps each queued item's render settings", () => {
  const queueItem = {
    start: 2.25,
    end: 18.5,
    playbackSpeed: 1.5,
    qualityPreset: "high",
    aspectRatio: "9:16",
    framing: { fitMode: "fill", focalX: 0.3, focalY: 0.7 },
    burnCaptions: true,
    highlightWords: true,
    captionStyle: { fontSize: 54, position: "top", color: "#eeeeee", highlightColor: "#ffcc00" },
    audioMix: {
      mediaId: "audio-1", start: 1.2, timelineStart: 0.5, duration: 8,
      fadeIn: 0.3, fadeOut: 0.4, gain: 0.7, sourceGain: 0.2,
    },
  };

  assert.deepEqual(buildClipExportPayload(queueItem), {
    start_seconds: 2.25,
    end_seconds: 18.5,
    playback_speed: 1.5,
    quality_preset: "high",
    aspect_ratio: "9:16",
    fit_mode: "fill",
    focal_x: 0.3,
    focal_y: 0.7,
    burn_captions: true,
    caption_word_highlight: true,
    caption_font_size: 54,
    caption_position: "top",
    caption_color: "#eeeeee",
    caption_highlight_color: "#ffcc00",
    audio_media_id: "audio-1",
    audio_start_seconds: 1.2,
    audio_timeline_start_seconds: 0.5,
    audio_duration_seconds: 8,
    audio_fade_in_seconds: 0.3,
    audio_fade_out_seconds: 0.4,
    audio_gain: 0.7,
    source_audio_gain: 0.2,
  });
});

test("batch export represents no external audio track as null", () => {
  const queueItem = {
    start: 0, end: 4, playbackSpeed: 1, qualityPreset: "standard",
    aspectRatio: "original", framing: { fitMode: "fit", focalX: 0.5, focalY: 0.5 },
    burnCaptions: false, highlightWords: false,
    captionStyle: { fontSize: 62, position: "bottom", color: "#ffffff", highlightColor: "#ffff00" },
    audioMix: { mediaId: "", start: 0, timelineStart: 0, duration: null, fadeIn: 0, fadeOut: 0, gain: 0.5, sourceGain: 1 },
  };
  assert.equal(buildClipExportPayload(queueItem).audio_media_id, null);
});

test("batch export reports refresh failures without hiding export errors", () => {
  assert.equal(
    formatBatchRefreshError("", new Error("offline")),
    "Exportação concluída, mas a lista de cortes não foi atualizada: offline",
  );
  assert.equal(
    formatBatchRefreshError("Lote interrompido.", new Error("offline")),
    "Lote interrompido. A atualização da lista também falhou: offline",
  );
});

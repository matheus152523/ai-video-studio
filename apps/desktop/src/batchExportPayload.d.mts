type ClipQualityPreset = "compact" | "standard" | "high";
type ClipAspectRatio = "original" | "9:16" | "16:9" | "1:1";
type ClipFitMode = "fit" | "fill";
type ClipCaptionPosition = "top" | "center" | "bottom";

type QueuedClipExport = {
  start: number;
  end: number;
  playbackSpeed: number;
  qualityPreset: ClipQualityPreset;
  aspectRatio: ClipAspectRatio;
  framing: { fitMode: ClipFitMode; focalX: number; focalY: number };
  burnCaptions: boolean;
  highlightWords: boolean;
  captionStyle: {
    fontSize: number;
    position: ClipCaptionPosition;
    color: string;
    highlightColor: string;
  };
  audioMix: {
    mediaId: string;
    start: number;
    timelineStart: number;
    duration: number | null;
    fadeIn: number;
    fadeOut: number;
    gain: number;
    sourceGain: number;
  };
};

export function buildClipExportPayload(queued: QueuedClipExport): {
  start_seconds: number;
  end_seconds: number;
  playback_speed: number;
  quality_preset: ClipQualityPreset;
  aspect_ratio: ClipAspectRatio;
  fit_mode: ClipFitMode;
  focal_x: number;
  focal_y: number;
  burn_captions: boolean;
  caption_word_highlight: boolean;
  caption_font_size: number;
  caption_position: ClipCaptionPosition;
  caption_color: string;
  caption_highlight_color: string;
  audio_media_id: string | null;
  audio_start_seconds: number;
  audio_timeline_start_seconds: number;
  audio_duration_seconds: number | null;
  audio_fade_in_seconds: number;
  audio_fade_out_seconds: number;
  audio_gain: number;
  source_audio_gain: number;
};

export function formatBatchRefreshError(currentError: string, refreshError: unknown): string;

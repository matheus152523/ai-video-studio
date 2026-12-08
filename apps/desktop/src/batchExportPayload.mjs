export function buildClipExportPayload(queued) {
  const audio = queued.audioMix;
  return {
    start_seconds: queued.start,
    end_seconds: queued.end,
    playback_speed: queued.playbackSpeed,
    quality_preset: queued.qualityPreset,
    aspect_ratio: queued.aspectRatio,
    fit_mode: queued.framing.fitMode,
    focal_x: queued.framing.focalX,
    focal_y: queued.framing.focalY,
    burn_captions: queued.burnCaptions,
    caption_word_highlight: queued.highlightWords,
    caption_font_size: queued.captionStyle.fontSize,
    caption_position: queued.captionStyle.position,
    caption_color: queued.captionStyle.color,
    caption_highlight_color: queued.captionStyle.highlightColor,
    audio_media_id: audio.mediaId || null,
    audio_start_seconds: audio.start,
    audio_timeline_start_seconds: audio.timelineStart,
    audio_duration_seconds: audio.duration,
    audio_fade_in_seconds: audio.fadeIn,
    audio_fade_out_seconds: audio.fadeOut,
    audio_gain: audio.gain,
    source_audio_gain: audio.sourceGain,
  };
}

export function formatBatchRefreshError(currentError, refreshError) {
  const detail = refreshError instanceof Error
    ? refreshError.message
    : "Não foi possível carregar os cortes.";
  return currentError
    ? `${currentError} A atualização da lista também falhou: ${detail}`
    : `Exportação concluída, mas a lista de cortes não foi atualizada: ${detail}`;
}

export function toPlayerPresentationSeconds(localSeconds, timelineAlignment) {
  if (!Number.isFinite(localSeconds) || localSeconds < 0 || !timelineAlignment) return null;
  if (timelineAlignment.canonical_domain !== "player_presentation_seconds") return null;
  if (timelineAlignment.offset_status !== "measured") return null;

  const offset = timelineAlignment.offset_to_canonical_seconds;
  if (!Number.isFinite(offset)) return null;
  const playerSeconds = localSeconds + offset;
  return playerSeconds >= 0 ? playerSeconds : null;
}

export function isPlayerPresentationTimestampBasis(timestampBasis) {
  return timestampBasis === "player_presentation_seconds";
}

export function suggestSpeechCuts(
  segments: readonly SpeechGapSegment[],
  mediaDuration: number,
  pauseThreshold: number,
  contextPadding: number,
  audioSilences?: readonly SpeechSilenceInterval[] | null,
): SpeechCutSuggestion[] {
  const ordered = segments
    .filter((segment) => Number.isFinite(segment.start) && Number.isFinite(segment.end)
      && segment.start >= 0 && segment.end > segment.start && segment.text.trim().length > 0)
    .map((segment) => ({ start: segment.start, end: segment.end, text: segment.text.trim() }))
    .sort((left, right) => left.start - right.start);
  const groups: { start: number; end: number; text: string[]; segmentCount: number; verifiedPauseCount: number }[] = [];
  for (const segment of ordered) {
    const previous = groups[groups.length - 1];
    let verifiedPause = false;
    if (previous) {
      if (audioSilences) {
        const gapStart = Math.max(0, previous.end);
        const gapEnd = segment.start;
        verifiedPause = audioSilences.some((silence) =>
          Math.min(silence.end_seconds, gapEnd) - Math.max(silence.start_seconds, gapStart) > pauseThreshold);
      } else {
        verifiedPause = segment.start - previous.end > pauseThreshold;
      }
    }
    if (previous && !verifiedPause) {
      previous.end = Math.max(previous.end, segment.end);
      previous.text.push(segment.text);
      previous.segmentCount += 1;
    } else {
      groups.push({
        start: segment.start,
        end: segment.end,
        text: [segment.text],
        segmentCount: 1,
        verifiedPauseCount: verifiedPause ? 1 : 0,
      });
    }
  }
  return groups.map((group) => ({
    start: Math.max(0, group.start - contextPadding),
    end: Math.min(mediaDuration, group.end + contextPadding),
    text: group.text.join(" ").slice(0, 1200),
    segmentCount: group.segmentCount,
    verifiedPauseCount: group.verifiedPauseCount,
  })).filter((group) => group.end > group.start);
}

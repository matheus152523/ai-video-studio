export type SpeechGapSegment = { start: number; end: number; text: string };
export type SpeechSilenceInterval = { start_seconds: number; end_seconds: number; duration_seconds: number };
export type SpeechCutSuggestion = { start: number; end: number; text: string; segmentCount: number; verifiedPauseCount: number };
export function suggestSpeechCuts(
  segments: readonly SpeechGapSegment[],
  mediaDuration: number,
  pauseThreshold: number,
  contextPadding: number,
  audioSilences?: readonly SpeechSilenceInterval[] | null,
): SpeechCutSuggestion[];

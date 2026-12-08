export type TimelineEvidence = {
  canonical_domain: string;
  offset_to_canonical_seconds: number | null;
  offset_status: "measured" | "unknown";
};

export function toPlayerPresentationSeconds(
  localSeconds: number,
  timelineAlignment: TimelineEvidence | null | undefined,
): number | null;

export function isPlayerPresentationTimestampBasis(timestampBasis: string | null | undefined): boolean;

export type TimeInterval = { start: number; end: number };
export function subtractInterval(
  start: number,
  end: number,
  cutStart: number,
  cutEnd: number,
  minDuration?: number,
): { overlap: number; intervals: TimeInterval[] };

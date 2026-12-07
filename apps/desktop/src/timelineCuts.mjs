export function subtractInterval(start, end, cutStart, cutEnd, minDuration = 0.05) {
  for (const value of [start, end, cutStart, cutEnd, minDuration]) {
    if (!Number.isFinite(value)) throw new TypeError("Timeline bounds must be finite numbers");
  }
  if (start < 0 || end <= start || cutEnd <= cutStart || minDuration < 0) {
    throw new RangeError("Timeline bounds are invalid");
  }

  const overlapStart = Math.max(start, cutStart);
  const overlapEnd = Math.min(end, cutEnd);
  if (overlapEnd <= overlapStart) {
    return { overlap: 0, intervals: [{ start, end }] };
  }

  const intervals = [];
  if (overlapStart - start >= minDuration) intervals.push({ start, end: overlapStart });
  if (end - overlapEnd >= minDuration) intervals.push({ start: overlapEnd, end });
  return { overlap: overlapEnd - overlapStart, intervals };
}

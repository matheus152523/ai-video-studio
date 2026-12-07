import assert from "node:assert/strict";
import test from "node:test";
import { subtractInterval } from "../src/timelineCuts.mjs";

test("splits around an interior transcript phrase", () => {
  assert.deepEqual(subtractInterval(0, 12, 4, 7), {
    overlap: 3,
    intervals: [{ start: 0, end: 4 }, { start: 7, end: 12 }],
  });
});

test("clips a phrase that overlaps the beginning or end", () => {
  assert.deepEqual(subtractInterval(5, 12, 2, 7), {
    overlap: 2, intervals: [{ start: 7, end: 12 }],
  });
  assert.deepEqual(subtractInterval(5, 12, 10, 14), {
    overlap: 2, intervals: [{ start: 5, end: 10 }],
  });
});

test("leaves a disjoint interval unchanged", () => {
  assert.deepEqual(subtractInterval(5, 8, 9, 10), {
    overlap: 0, intervals: [{ start: 5, end: 8 }],
  });
});

test("does not create tiny fragments or an empty clip", () => {
  assert.deepEqual(subtractInterval(0, 10, 0, 10), { overlap: 10, intervals: [] });
  assert.deepEqual(subtractInterval(0, 10, 0.02, 9.98), {
    overlap: 9.96, intervals: [],
  });
});

test("rejects invalid time ranges", () => {
  assert.throws(() => subtractInterval(2, 2, 1, 3), RangeError);
  assert.throws(() => subtractInterval(0, 2, 3, 2), RangeError);
  assert.throws(() => subtractInterval(0, Number.NaN, 1, 2), TypeError);
});

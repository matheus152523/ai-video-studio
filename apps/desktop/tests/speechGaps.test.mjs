import test from "node:test";
import assert from "node:assert/strict";
import { suggestSpeechCuts } from "../src/speechGaps.mjs";

const segments = [
  { start: 0, end: 1, text: "Primeiro" },
  { start: 2, end: 2.5, text: "Segundo" },
  { start: 4, end: 4.5, text: "Terceiro" },
];

test("preserves timestamp-only pause suggestions before audio analysis", () => {
  const cuts = suggestSpeechCuts(segments, 10, 0.8, 0);
  assert.equal(cuts.length, 3);
  assert.equal(cuts[0].verifiedPauseCount, 0);
});

test("audio mode splits only at measured quiet intervals and combines the transcript context", () => {
  const cuts = suggestSpeechCuts(segments, 10, 1, 0.1, [
    { start_seconds: 1.2, end_seconds: 1.8, duration_seconds: 0.6 },
    { start_seconds: 2.6, end_seconds: 4, duration_seconds: 1.4 },
  ]);
  assert.equal(cuts.length, 2);
  assert.equal(cuts[0].text, "Primeiro Segundo");
  assert.equal(cuts[0].verifiedPauseCount, 0);
  assert.equal(cuts[1].text, "Terceiro");
  assert.equal(cuts[1].verifiedPauseCount, 1);
});

test("audio results prevent a transcript timestamp gap without matching silence from creating a split", () => {
  const cuts = suggestSpeechCuts(segments.slice(0, 2), 10, 0.8, 0, []);
  assert.equal(cuts.length, 1);
  assert.equal(cuts[0].text, "Primeiro Segundo");
});

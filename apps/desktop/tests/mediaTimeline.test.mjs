import assert from "node:assert/strict";
import test from "node:test";
import { isPlayerPresentationTimestampBasis, toPlayerPresentationSeconds } from "../src/mediaTimeline.mjs";

const measuredAlignment = {
  canonical_domain: "player_presentation_seconds",
  offset_status: "measured",
  offset_to_canonical_seconds: 1.25,
};

test("maps local event times into the player timeline using measured offsets", () => {
  assert.equal(toPlayerPresentationSeconds(2.5, measuredAlignment), 3.75);
});

test("preserves measured negative offsets when the mapped time remains playable", () => {
  assert.equal(toPlayerPresentationSeconds(2, { ...measuredAlignment, offset_to_canonical_seconds: -0.5 }), 1.5);
});

test("does not guess when the offset is unknown or belongs to another timeline", () => {
  assert.equal(toPlayerPresentationSeconds(2, { ...measuredAlignment, offset_status: "unknown", offset_to_canonical_seconds: null }), null);
  assert.equal(toPlayerPresentationSeconds(2, { ...measuredAlignment, canonical_domain: "audio_local_seconds" }), null);
});

test("rejects invalid local times, offsets, and negative mapped player times", () => {
  assert.equal(toPlayerPresentationSeconds(Number.NaN, measuredAlignment), null);
  assert.equal(toPlayerPresentationSeconds(1, { ...measuredAlignment, offset_to_canonical_seconds: Number.NaN }), null);
  assert.equal(toPlayerPresentationSeconds(0.25, { ...measuredAlignment, offset_to_canonical_seconds: -1 }), null);
});

test("allows player actions only for timestamps explicitly expressed in the player domain", () => {
  assert.equal(isPlayerPresentationTimestampBasis("player_presentation_seconds"), true);
  assert.equal(isPlayerPresentationTimestampBasis("transcript_local_seconds"), false);
  assert.equal(isPlayerPresentationTimestampBasis(undefined), false);
});

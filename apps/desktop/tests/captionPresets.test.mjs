import assert from "node:assert/strict";
import test from "node:test";
import { appendCaptionPreset, parseCaptionPresets, removeCaptionPreset } from "../src/captionPresets.mjs";

const preset = (overrides = {}) => ({ id: "clean", name: "Clean", style: { fontSize: 62, position: "bottom", color: "#ffffff", highlightColor: "#ffff00" }, highlightWords: false, ...overrides });

test("loads saved local presets and ignores malformed or duplicate entries", () => {
  const loaded = parseCaptionPresets(JSON.stringify([preset(), preset({ id: "duplicate", name: " clean " }), { id: "bad" }]));
  assert.equal(loaded.length, 1);
  assert.equal(loaded[0].name, "Clean");
});

test("trims names and rejects duplicate names case insensitively", () => {
  const saved = appendCaptionPreset([], preset({ name: "  Bold  " }));
  assert.equal(saved[0].name, "Bold");
  assert.throws(() => appendCaptionPreset(saved, preset({ id: "other", name: "bold" })), /already exists/);
});

test("rejects unsafe styles and more than 30 presets", () => {
  assert.throws(() => appendCaptionPreset([], preset({ style: { ...preset().style, fontSize: 300 } })), /invalid/);
  const many = Array.from({ length: 30 }, (_, index) => preset({ id: String(index), name: String(index) }));
  assert.throws(() => appendCaptionPreset(many, preset({ id: "31", name: "31" })), /30/);
});

test("removes only the selected preset", () => {
  const result = removeCaptionPreset([preset(), preset({ id: "fun", name: "Fun" })], "clean");
  assert.deepEqual(result.map((item) => item.id), ["fun"]);
});

test("rejects oversized local storage payloads", () => {
  assert.deepEqual(parseCaptionPresets("x".repeat(100_001)), []);
});

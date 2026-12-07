const MAX_PRESETS = 30;
const MAX_STORAGE_CHARS = 100_000;
const COLOR = /^#[0-9a-f]{6}$/i;

function isPreset(value) {
  return value && typeof value === "object"
    && typeof value.id === "string" && value.id.length > 0 && value.id.length <= 80
    && typeof value.name === "string" && value.name.trim().length > 0 && value.name.trim().length <= 40
    && value.style && typeof value.style === "object"
    && Number.isInteger(value.style.fontSize) && value.style.fontSize >= 24 && value.style.fontSize <= 100
    && ["top", "center", "bottom"].includes(value.style.position)
    && typeof value.style.color === "string" && COLOR.test(value.style.color)
    && typeof value.style.highlightColor === "string" && COLOR.test(value.style.highlightColor)
    && typeof value.highlightWords === "boolean";
}

export function parseCaptionPresets(serialized) {
  if (typeof serialized !== "string" || serialized.length > MAX_STORAGE_CHARS) return [];
  let values;
  try { values = JSON.parse(serialized); } catch { return []; }
  if (!Array.isArray(values)) return [];
  const result = [];
  const ids = new Set();
  const names = new Set();
  for (const value of values) {
    if (!isPreset(value)) continue;
    const name = value.name.trim();
    const key = name.toLocaleLowerCase();
    if (ids.has(value.id) || names.has(key)) continue;
    ids.add(value.id);
    names.add(key);
    result.push({ ...value, name, style: { ...value.style } });
    if (result.length === MAX_PRESETS) break;
  }
  return result;
}

export function appendCaptionPreset(presets, candidate) {
  if (!isPreset(candidate)) throw new TypeError("Caption preset values are invalid");
  const name = candidate.name.trim();
  if (presets.length >= MAX_PRESETS) throw new RangeError("At most 30 caption presets can be saved");
  if (presets.some((preset) => preset.name.toLocaleLowerCase() === name.toLocaleLowerCase())) {
    throw new RangeError("A caption preset with this name already exists");
  }
  if (presets.some((preset) => preset.id === candidate.id)) throw new RangeError("Caption preset id already exists");
  return [...presets, { ...candidate, name, style: { ...candidate.style } }];
}

export function removeCaptionPreset(presets, presetId) {
  return presets.filter((preset) => preset.id !== presetId);
}

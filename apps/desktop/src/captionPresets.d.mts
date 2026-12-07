export type CaptionPreset = {
  id: string;
  name: string;
  style: { fontSize: number; position: "top" | "center" | "bottom"; color: string; highlightColor: string };
  highlightWords: boolean;
};
export function parseCaptionPresets(serialized: string | null): CaptionPreset[];
export function appendCaptionPreset(presets: CaptionPreset[], candidate: CaptionPreset): CaptionPreset[];
export function removeCaptionPreset(presets: CaptionPreset[], presetId: string): CaptionPreset[];

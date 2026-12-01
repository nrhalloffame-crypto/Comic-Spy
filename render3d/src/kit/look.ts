// The looks compared in the style grid (Stage 1). The owner chose C, "noir" (2026-12-01): it is the
// default for every Comic Spy 3D scene. A and B stay available for comparison and special cases.
export type LookName = 'toon' | 'ink' | 'noir' | 'comic';

export type Light = {intensity: number; color: string};

export type Look = {
  name: LookName;
  label: string;
  toonSteps: number; // 2 = hard comic light/shadow, 3 = classic cel shading
  outline: boolean; // ink lines around every shape
  outlineThickness: number;
  rain: boolean;
  fog: boolean;
  glow: boolean; // lamp glow sprites
  background: string;
  ambient: Light;
  key: Light; // warm light from the lamp side
  fill: Light; // cool light from behind
  characterTint: number; // 1 = as textured; below 1 darkens characters for night scenes
  rim: {color: string; strength: number} | null; // edge light that separates figures from the dark
};

export const LOOKS: Record<LookName, Look> = {
  toon: {
    name: 'toon', label: 'A · toon only', toonSteps: 3, outline: false, outlineThickness: 0,
    rain: false, fog: false, glow: false, background: '#2a3346',
    ambient: {intensity: 0.55, color: '#8fa0c8'}, key: {intensity: 1.6, color: '#ffd9a8'},
    fill: {intensity: 0.9, color: '#6f8fd8'}, characterTint: 1, rim: null,
  },
  ink: {
    name: 'ink', label: 'B · toon + ink outlines', toonSteps: 3, outline: true, outlineThickness: 0.007,
    rain: false, fog: false, glow: false, background: '#2a3346',
    ambient: {intensity: 0.55, color: '#8fa0c8'}, key: {intensity: 1.6, color: '#ffd9a8'},
    fill: {intensity: 0.9, color: '#6f8fd8'}, characterTint: 1, rim: null,
  },
  noir: {
    name: 'noir', label: 'C · noir: ink, rain, fog, lamp glow, cool rim light', toonSteps: 2, outline: true,
    outlineThickness: 0.008, rain: true, fog: true, glow: true, background: '#0b0f1a',
    ambient: {intensity: 0.22, color: '#6f80b0'}, key: {intensity: 1.05, color: '#ffc98a'},
    fill: {intensity: 0.5, color: '#4f6fb8'}, characterTint: 0.72, rim: {color: '#8fb4ff', strength: 0.6},
  },
  comic: {
    // Daytime classic-comic look of the approved CS-002 panels: bright flat colours, 3 hard bands, bold ink.
    name: 'comic', label: 'Comic day: bright flat colour, bold ink', toonSteps: 3, outline: true,
    outlineThickness: 0.0095, rain: false, fog: false, glow: false, background: '#dfe6ea',
    ambient: {intensity: 0.85, color: '#f4f1ea'}, key: {intensity: 1.35, color: '#fff7ea'},
    fill: {intensity: 0.45, color: '#c9d8ff'}, characterTint: 1, rim: null,
  },
};

export const DEFAULT_LOOK: LookName = 'noir';

export const look = (name: string | undefined): Look =>
  LOOKS[(name as LookName) || DEFAULT_LOOK] || LOOKS[DEFAULT_LOOK];

// The looks compared in the style grid (Stage 1). The owner picks one; it becomes the default.
export type LookName = 'toon' | 'ink' | 'noir';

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
  ambient: number;
};

export const LOOKS: Record<LookName, Look> = {
  toon: {
    name: 'toon', label: 'A · toon only', toonSteps: 3, outline: false, outlineThickness: 0,
    rain: false, fog: false, glow: false, background: '#2a3346', ambient: 0.55,
  },
  ink: {
    name: 'ink', label: 'B · toon + ink outlines', toonSteps: 3, outline: true, outlineThickness: 0.004,
    rain: false, fog: false, glow: false, background: '#2a3346', ambient: 0.55,
  },
  noir: {
    name: 'noir', label: 'C · ink + rain, fog and lamp glow', toonSteps: 2, outline: true, outlineThickness: 0.0045,
    rain: true, fog: true, glow: true, background: '#0b0f1a', ambient: 0.28,
  },
};

export const look = (name: string | undefined): Look => LOOKS[(name as LookName) || 'noir'] || LOOKS.noir;

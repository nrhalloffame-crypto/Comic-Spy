// Cartoon faces (blender/face_kit.py builds them): expressions, talking mouth shapes and blinking, computed from
// the scene time alone so every render of a frame is identical.
//
//   face={{expr: [{at: 0, name: 'smug'}, {at: 2.4, name: 'shocked'}],
//          visemes: [{at: 0.0, v: 'X'}, {at: 0.12, v: 'C'}, ...],   // Rhubarb Lip Sync output
//          blink: true}}
import * as THREE from 'three';

export type Expression = 'neutral' | 'happy' | 'grin' | 'angry' | 'sad' | 'shocked' | 'smug' | 'closed';
export type Viseme = 'A' | 'B' | 'C' | 'D' | 'E' | 'F' | 'G' | 'H' | 'X';
export type FaceTrack = {
  expr?: {at: number; name: Expression; amount?: number}[];
  visemes?: {at: number; v: Viseme}[];
  blink?: boolean; // automatic blinks every few seconds (default on)
  seed?: number; // varies the blink rhythm between characters
};

/** Each expression is a mix of the lid, brow and mouth shapes. */
export const EXPRESSIONS: Record<Expression, Record<string, number>> = {
  neutral: {},
  happy: {lids_happy: 0.85, brows_raise: 0.35, mouth_smile: 1},
  grin: {lids_happy: 1, brows_raise: 0.5, mouth_grin: 1},
  angry: {lids_angry: 1, brows_angry: 1, mouth_angry: 1},
  sad: {lids_sad: 1, brows_sad: 1, mouth_frown: 1},
  shocked: {lids_wide: 1, brows_shocked: 1, mouth_shocked: 1},
  smug: {lids_smug: 1, brows_smug: 1, mouth_smirk: 1},
  closed: {lids_blink: 1}, // eyes shut (asleep, wincing)
};

const EXPR_RAMP = 0.18; // seconds to move from one expression to the next
const VISEME_RAMP = 0.05;

function mix(into: Record<string, number>, from: Record<string, number>, k: number): void {
  for (const [name, w] of Object.entries(from)) into[name] = (into[name] ?? 0) + w * k;
}

function hash(n: number): number {
  const x = Math.sin(n * 127.1 + 311.7) * 43758.5453;
  return x - Math.floor(x);
}

/** Lid closure (0..1) at time t: a quick blink every 2.6–4.4 s. */
export function blinkAt(t: number, seed = 0): number {
  let start = 0.8 + hash(seed) * 1.5;
  let i = 0;
  while (start <= t) {
    const d = t - start;
    if (d < 0.16) return d < 0.07 ? d / 0.07 : 1 - (d - 0.07) / 0.09;
    i += 1;
    start += 2.6 + hash(seed * 31 + i) * 1.8;
  }
  return 0;
}

/** The morph-target weights for a face at time t. */
export function faceWeights(track: FaceTrack, t: number): Record<string, number> {
  const out: Record<string, number> = {};
  const ex = track.expr ?? [];
  let i = -1;
  for (let k = 0; k < ex.length; k++) if (ex[k].at <= t) i = k;
  const talking = (() => {
    const vs = track.visemes ?? [];
    let j = -1;
    for (let k = 0; k < vs.length; k++) if (vs[k].at <= t) j = k;
    if (j < 0) return false;
    const cur = vs[j];
    const prev = j > 0 ? vs[j - 1] : null;
    const k = prev ? Math.min(1, (t - cur.at) / VISEME_RAMP) : 1;
    if (cur.v !== 'X') out[`v_${cur.v}`] = (out[`v_${cur.v}`] ?? 0) + k;
    if (prev && prev.v !== 'X' && k < 1) out[`v_${prev.v}`] = (out[`v_${prev.v}`] ?? 0) + (1 - k);
    return cur.v !== 'X';
  })();
  const exprMix: Record<string, number> = {};
  if (i >= 0) {
    const cur = ex[i];
    const prev = i > 0 ? ex[i - 1] : null;
    const k = prev ? Math.min(1, (t - cur.at) / EXPR_RAMP) : 1;
    mix(exprMix, EXPRESSIONS[cur.name] ?? {}, k * (cur.amount ?? 1));
    if (prev && k < 1) mix(exprMix, EXPRESSIONS[prev.name] ?? {}, (1 - k) * (prev.amount ?? 1));
  }
  for (const [name, w] of Object.entries(exprMix)) {
    // while talking, the expression keeps the eyes and brows but only part of its mouth shape
    out[name] = (out[name] ?? 0) + (talking && name.startsWith('mouth_') ? w * 0.35 : w);
  }
  if (track.blink !== false) out.lids_blink = Math.max(out.lids_blink ?? 0, blinkAt(t, track.seed ?? 0));
  return out;
}

/** Meshes of a character that carry face shapes (lids, brows, mouth). */
export function faceMeshes(root: THREE.Object3D): THREE.Mesh[] {
  const out: THREE.Mesh[] = [];
  root.traverse((o) => {
    const m = o as THREE.Mesh;
    if (m.isMesh && m.morphTargetDictionary && m.morphTargetInfluences) out.push(m);
  });
  return out;
}

export function applyFace(meshes: THREE.Mesh[], weights: Record<string, number>): void {
  for (const m of meshes) {
    const dict = m.morphTargetDictionary!;
    const inf = m.morphTargetInfluences!;
    inf.fill(0);
    for (const [name, w] of Object.entries(weights)) {
      const idx = dict[name];
      if (idx !== undefined) inf[idx] = Math.min(Math.max(w, 0), 1);
    }
  }
}

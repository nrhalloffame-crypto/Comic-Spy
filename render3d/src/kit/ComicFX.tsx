// Comic-book effects layer for stop-motion panels (docs/STOP_MOTION.md · "Comic effects"). Drawn on top of the
// drawings: sound-effect bursts, action and focus lines, an impact frame, and a printed-paper finish. Ideas after
// the bright-kit comic look (_comic.js / _anime.js, used with the developer's permission), rebuilt here in SVG.
// Everything boils and steps at 12 fps, like hand-drawn comic animation, and is seeded: same frame, same picture.
import React from 'react';
import {AbsoluteFill, continueRender, delayRender, staticFile, useCurrentFrame, useVideoConfig} from 'remotion';
import {clamp, rng} from './rng';

export const INK = '#111014';
export const YEL = '#ffe02e';
export const RED = '#ff2e3a';
export const PAPER = '#f3e2c0';
export const STEP_FPS = 12;
/** Time snapped to 12 fps: comic motion moves in steps, not glides. */
export const stepped = (t: number, fps = STEP_FPS) => Math.floor(t * fps) / fps;

// Bangers (SIL Open Font License) for lettering, installed into the image; falls back to a heavy sans.
export const LETTERING = "'Bangers', 'DejaVu Sans', 'Liberation Sans', sans-serif";
if (typeof document !== 'undefined' && typeof FontFace !== 'undefined') {
  const handle = delayRender('Bangers font');
  const font = new FontFace('Bangers', `url(${staticFile('fonts/Bangers-Regular.ttf')}) format('truetype')`);
  font.load().then((f) => {document.fonts.add(f); continueRender(handle);}).catch(() => continueRender(handle));
}

const outBack = (k: number) => {
  const c1 = 1.70158;
  const c3 = c1 + 1;
  return 1 + c3 * Math.pow(k - 1, 3) + c1 * Math.pow(k - 1, 2);
};

export type FX =
  | {kind: 'burst'; at: number; dur?: number; x: number; y: number; r: number; text: string; rot?: number}
  | {kind: 'impact'; at: number; cx: number; cy: number; dur?: number}
  | {kind: 'lines'; at: number; dur: number; cx: number; cy: number; r0?: number; n?: number}
  | {kind: 'focus'; at: number; dur: number; cx?: number; cy?: number};

/** Radiating ink wedges from (cx, cy), clear inside r0; re-drawn every 1/12 s so they boil. */
const Radiate: React.FC<{w: number; h: number; cx: number; cy: number; t: number; r0: number; n: number;
  color: string; opacity: number; seed: number; thick: [number, number]}> = ({w, h, cx, cy, t, r0, n, color,
  opacity, seed, thick}) => {
  const R = rng(seed * 977 + Math.floor(t * STEP_FPS));
  const far = Math.hypot(w, h);
  const wedges = Array.from({length: n}, (_, i) => {
    const a = (i / n) * Math.PI * 2 + R() * 0.08;
    const d = r0 * (1 + R() * 0.45);
    const half = (thick[0] + R() * (thick[1] - thick[0])) / far;  // angular half-width at the far end
    const p = (ang: number, rad: number) => `${cx + Math.cos(ang) * rad},${cy + Math.sin(ang) * rad}`;
    return `${p(a, d)} ${p(a - half, far)} ${p(a + half, far)}`;
  });
  return (
    <svg width={w} height={h} style={{position: 'absolute', left: 0, top: 0}}>
      {wedges.map((pts, i) => <polygon key={i} points={pts} fill={color} opacity={opacity} />)}
    </svg>
  );
};

/** A jagged sound-effect burst with comic lettering; pops in, wobbles on twos, snaps away. */
const Burst: React.FC<{fx: Extract<FX, {kind: 'burst'}>; t: number}> = ({fx, t}) => {
  const dur = fx.dur ?? 0.9;
  const since = t - fx.at;
  if (since < 0 || since > dur) return null;
  const pop = outBack(clamp(since / 0.16));
  const out = since > dur - 0.12 ? clamp((dur - since) / 0.12) : 1;
  const s = pop * (0.6 + 0.4 * out);
  const R0 = rng(Math.round(fx.at * 1000) + fx.text.length);
  const spikes = 14;
  const pts: string[] = [];
  for (let i = 0; i < spikes * 2; i++) {
    const a = (i / (spikes * 2)) * Math.PI * 2;
    const rad = i % 2 === 0 ? fx.r * (1 + R0() * 0.25) : fx.r * (0.58 + R0() * 0.12);
    pts.push(`${Math.cos(a) * rad},${Math.sin(a) * rad * 0.82}`);
  }
  const wob = rng(Math.floor(t * STEP_FPS) + 31);
  const rot = (fx.rot ?? -8) + (wob() - 0.5) * 3;
  const size = fx.r * (fx.text.length > 4 ? 0.62 : 0.78);
  return (
    <svg width={fx.r * 3} height={fx.r * 3} viewBox={`${-fx.r * 1.5} ${-fx.r * 1.5} ${fx.r * 3} ${fx.r * 3}`}
      style={{position: 'absolute', left: fx.x - fx.r * 1.5, top: fx.y - fx.r * 1.5, opacity: out,
        transform: `rotate(${rot}deg) scale(${s})`, overflow: 'visible'}}>
      <polygon points={pts.join(' ')} fill={RED} transform="translate(10 8)" />
      <polygon points={pts.join(' ')} fill={YEL} stroke={INK} strokeWidth={9} strokeLinejoin="round" />
      <text x={0} y={size * 0.34} textAnchor="middle" fontFamily={LETTERING} fontSize={size} fill={RED}
        stroke={INK} strokeWidth={size * 0.09} paintOrder="stroke" letterSpacing={2}
        style={{fontStyle: 'italic'}}>{fx.text}</text>
    </svg>
  );
};

/** Printed-paper finish: warm paper tone and a faint Ben-Day dot screen, strongest toward the edges. */
export const PrintFinish: React.FC<{w: number; h: number; id: string}> = ({w, h, id}) => (
  <AbsoluteFill style={{pointerEvents: 'none'}}>
    <AbsoluteFill style={{background: PAPER, opacity: 0.14, mixBlendMode: 'multiply'}} />
    <svg width={w} height={h} style={{position: 'absolute', left: 0, top: 0, mixBlendMode: 'multiply'}}>
      <defs>
        <pattern id={`dots-${id}`} width={10} height={10} patternUnits="userSpaceOnUse"
          patternTransform="rotate(15)">
          <circle cx={5} cy={5} r={2.1} fill={INK} />
        </pattern>
        <radialGradient id={`edge-${id}`} cx="50%" cy="50%" r="75%">
          <stop offset="55%" stopColor="#fff" stopOpacity={0.035} />
          <stop offset="100%" stopColor="#fff" stopOpacity={0.16} />
        </radialGradient>
        <mask id={`mask-${id}`}><rect width={w} height={h} fill={`url(#edge-${id})`} /></mask>
      </defs>
      <rect width={w} height={h} fill={`url(#dots-${id})`} mask={`url(#mask-${id})`} />
    </svg>
  </AbsoluteFill>
);

/** All effects for one panel, in the panel's own coordinates (w × h). */
export const ComicFX: React.FC<{fx: FX[]; w: number; h: number; id: string}> = ({fx, w, h, id}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const t = frame / fps;
  const ts = stepped(t);
  return (
    <AbsoluteFill style={{pointerEvents: 'none', overflow: 'hidden'}}>
      <PrintFinish w={w} h={h} id={id} />
      {fx.map((f, i) => {
        if (f.kind === 'lines' && t >= f.at && t < f.at + f.dur) {
          return <Radiate key={i} w={w} h={h} cx={f.cx} cy={f.cy} t={ts} r0={f.r0 ?? 360} n={f.n ?? 56}
            color={INK} opacity={0.75} seed={i + 1} thick={[6, 26]} />;
        }
        if (f.kind === 'focus' && t >= f.at && t < f.at + f.dur) {
          return <Radiate key={i} w={w} h={h} cx={f.cx ?? w / 2} cy={f.cy ?? h / 2} t={ts}
            r0={Math.min(w, h) * 0.42} n={90} color={INK} opacity={0.32} seed={i + 7} thick={[2, 9]} />;
        }
        if (f.kind === 'impact' && t >= f.at && t < f.at + (f.dur ?? 3 / fps)) {
          return (
            <AbsoluteFill key={i}>
              <AbsoluteFill style={{background: INK}} />
              <Radiate w={w} h={h} cx={f.cx} cy={f.cy} t={ts} r0={Math.min(w, h) * 0.12} n={44} color="#fffbe8"
                opacity={1} seed={i + 13} thick={[10, 46]} />
            </AbsoluteFill>
          );
        }
        if (f.kind === 'burst') return <Burst key={i} fx={f} t={t} />;
        return null;
      })}
    </AbsoluteFill>
  );
};

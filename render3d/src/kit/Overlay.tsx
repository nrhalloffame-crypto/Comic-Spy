// On-screen text in the channel's format: burned-in two-line captions, source labels, the
// "Illustrated reconstruction" badge, name tags and the red circle. Same look as the 2D renderer.
import React from 'react';
import {AbsoluteFill, interpolate, useCurrentFrame, useVideoConfig} from 'remotion';

export const FONT = "'Liberation Sans', 'DejaVu Sans', Arial, Helvetica, sans-serif";

/** Split a sentence into caption chunks of at most `max` words, timed in proportion to their length. */
export function captionChunks(sentences: {start: number; end: number; text: string}[], max = 7) {
  const out: {start: number; end: number; text: string}[] = [];
  for (const s of sentences) {
    const words = s.text.split(/\s+/);
    const n = Math.ceil(words.length / max);
    const per = Math.ceil(words.length / n);
    const chunks = Array.from({length: n}, (_, i) => words.slice(i * per, (i + 1) * per).join(' '));
    const total = chunks.reduce((a, c) => a + c.length, 0);
    let t = s.start;
    for (const c of chunks) {
      const d = ((s.end - s.start) * c.length) / total;
      out.push({start: t, end: t + d, text: c});
      t += d;
    }
  }
  return out;
}

export const Captions: React.FC<{chunks: {start: number; end: number; text: string}[]; y: (t: number) => number}> = ({
  chunks, y,
}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const t = frame / fps;
  const c = chunks.find((k) => t >= k.start && t < k.end + 0.12);
  if (!c) return null;
  return (
    <AbsoluteFill style={{pointerEvents: 'none'}}>
      <div style={{
        position: 'absolute', left: 90, right: 90, top: y(t), textAlign: 'center', fontFamily: FONT,
        fontWeight: 700, fontSize: 64, lineHeight: 1.15, color: '#ffffff',
        WebkitTextStroke: '10px #111111', paintOrder: 'stroke fill',
        textShadow: '0 4px 0 rgba(0,0,0,0.45)',
      }}>{c.text}</div>
    </AbsoluteFill>
  );
};

export const Badge: React.FC<{x: number; y: number; text: string; size?: number}> = ({x, y, text, size = 30}) => (
  <div style={{
    position: 'absolute', left: x, top: y, padding: `${size * 0.3}px ${size * 0.55}px`, background: '#dbe9f4',
    border: '3px solid #1c2733', borderRadius: 10, fontFamily: FONT, fontWeight: 700, fontSize: size,
    lineHeight: 1.05, color: '#1c2733', textAlign: 'center', maxWidth: size * 9,
  }}>{text}</div>
);

export const Label: React.FC<{x: number; y: number; text: string; size?: number; color?: string; center?: boolean}> = ({
  x, y, text, size = 30, color = '#1d1d1d', center,
}) => (
  <div style={{
    position: 'absolute', left: center ? 0 : x, right: center ? 0 : undefined, top: y, fontFamily: FONT,
    fontWeight: 700, fontSize: size, color, textAlign: center ? 'center' : 'left',
  }}>{text}</div>
);

export const NameTag: React.FC<{y: number; text: string}> = ({y, text}) => (
  <div style={{position: 'absolute', left: 0, right: 0, top: y, display: 'flex', justifyContent: 'center'}}>
    <div style={{
      padding: '14px 34px', background: '#ece7dc', border: '4px solid #1c1c1c', borderRadius: 6, fontFamily: FONT,
      fontSize: 46, color: '#1c1c1c', boxShadow: '0 6px 0 rgba(0,0,0,0.35)',
    }}>{text}</div>
  </div>
);

/** A red circle that pops in at `from` (seconds, relative to its sequence) and gently pulses. */
export const RedCircle: React.FC<{cx: number; cy: number; r: number; from: number; stroke?: number}> = ({
  cx, cy, r, from, stroke = 14,
}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const t = frame / fps - from;
  if (t < 0) return null;
  const pop = interpolate(t, [0, 0.18, 0.32], [0.6, 1.12, 1], {extrapolateRight: 'clamp'});
  const pulse = 1 + 0.035 * Math.sin(t * 5.5);
  const rr = r * pop * pulse;
  return (
    <svg style={{position: 'absolute', left: 0, top: 0, width: '100%', height: '100%', pointerEvents: 'none'}}>
      <circle cx={cx} cy={cy} r={rr} fill="none" stroke="#e01b1b" strokeWidth={stroke} />
    </svg>
  );
};

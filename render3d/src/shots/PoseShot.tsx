// Stop-motion panel (docs/STOP_MOTION.md): key poses drawn by the image model in the house style, played with
// holds, an impact flash, camera shake and a slow push-in, inside CS-002's P2 layout (header, square frame,
// badge, credit, red circle, captions), with that panel's narration and sound effects.
import React from 'react';
import {AbsoluteFill, Audio, Img, interpolate, Sequence, useCurrentFrame, useVideoConfig} from 'remotion';
import {asset} from '../kit/assets';
import {rng} from '../kit/rng';
import {Captions, captionChunks, FONT, Label, RedCircle} from '../kit/Overlay';
import {DIR, LABELS, PANELS, SENTENCES, SFX} from '../episodes/cs002';

export type PoseFrame = {file: string; at: number; impact?: boolean; shake?: number};
export type PoseManifest = {
  episode: string; panel: string; sequence: string; duration: number; frames: PoseFrame[];
  circle?: {at: number; cx: number; cy: number; r: number} | null;
};
export type PoseShotProps = {manifest: PoseManifest; dir: string};

export const POSE_DEFAULT: PoseShotProps = {
  dir: `${DIR}/poses/P2_fight`,
  manifest: {episode: 'CS-002', panel: 'P2', sequence: 'fight', duration: PANELS[1].end - PANELS[1].start,
    frames: [{file: '00.png', at: 0}], circle: null},
};

const Poses: React.FC<{m: PoseManifest; dir: string}> = ({m, dir}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const t = frame / fps;
  let i = 0;
  while (i < m.frames.length - 1 && m.frames[i + 1].at <= t) i++;
  const cur = m.frames[i];
  // camera shake after an impact or a heavy landing: decays over 0.3 s, seeded so every render matches
  let dx = 0;
  let dy = 0;
  for (const f of m.frames) {
    const amp = f.shake ?? (f.impact ? 0.035 : 0);
    const since = t - f.at;
    if (amp > 0 && since >= 0 && since < 0.3) {
      const k = (1 - since / 0.3) * amp * 1080;
      const r = rng(frame * 7919 + Math.round(f.at * 1000));
      dx += (r() * 2 - 1) * k;
      dy += (r() * 2 - 1) * k;
    }
  }
  const push = interpolate(t, [0, m.duration], [1.0, 1.06]);
  const flash = cur.impact ? interpolate(t - cur.at, [0, 2 / fps, 5 / fps], [0.85, 0.6, 0], {extrapolateRight: 'clamp'}) : 0;
  return (
    <AbsoluteFill style={{overflow: 'hidden', background: '#111'}}>
      <Img src={asset(`${dir}/${cur.file}`)} style={{
        position: 'absolute', width: '100%', height: '100%', objectFit: 'cover', objectPosition: '50% 50%',
        transform: `translate(${dx}px, ${dy}px) scale(${push})`,
      }} />
      {flash > 0 ? <AbsoluteFill style={{background: '#fffbe8', opacity: flash}} /> : null}
    </AbsoluteFill>
  );
};

export const PoseShot: React.FC<PoseShotProps> = ({manifest, dir}) => {
  const p = PANELS.find((x) => x.id === manifest.panel) ?? PANELS[1];
  const chunks = captionChunks(SENTENCES.filter((s) => s.start >= p.start - 0.05 && s.start < p.end)
    .map((s) => ({...s, start: s.start - p.start, end: s.end - p.start})), 7);
  const {fps} = useVideoConfig();
  const c = manifest.circle;
  return (
    <AbsoluteFill style={{background: 'linear-gradient(#3a3a3a, #161616)', fontFamily: FONT}}>
      <Label x={0} y={60} center text={LABELS.screen} size={58} color="#ffffff" />
      <Label x={0} y={140} center text={LABELS.badge} size={34} color="#d9d9d9" />
      <div style={{position: 'absolute', left: 0, top: 300, width: 1080, height: 1080, overflow: 'hidden'}}>
        <Poses m={manifest} dir={dir} />
        {c ? <RedCircle cx={c.cx} cy={c.cy} r={c.r} from={c.at} /> : null}
      </div>
      <Label x={0} y={1560} center text={LABELS.badge} size={34} color="#d9d9d9" />
      <Label x={0} y={1820} center text={LABELS.credit} size={22} color="#bdbdbd" />
      <Captions chunks={chunks} y={() => 1405} />  {/* below the frame: the action fills its lower half */}
      <Audio src={asset(`${DIR}/narration_${manifest.panel}.wav`)} />
      {SFX.filter((s) => s.at >= p.start && s.at < p.end).map((s) => (
        <Sequence key={s.file + s.at} from={Math.round((s.at - p.start) * fps)}>
          <Audio src={asset(`${DIR}/${s.file}`)} volume={s.volume} />
        </Sequence>
      ))}
    </AbsoluteFill>
  );
};


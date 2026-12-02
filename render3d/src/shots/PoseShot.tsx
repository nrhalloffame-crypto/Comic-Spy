// Stop-motion panels (docs/STOP_MOTION.md): poses drawn by the image model in the house style (no text in them),
// played with holds, an impact flash, camera shake and a slow push-in. Labels, badge, name tag, red circles and
// captions are added here, in each CS-002 panel's layout, so their wording is always exact.
import React from 'react';
import {AbsoluteFill, Audio, Img, interpolate, Sequence, useCurrentFrame, useVideoConfig} from 'remotion';
import {asset} from '../kit/assets';
import {rng} from '../kit/rng';
import {Badge, Captions, captionChunks, FONT, Label, NameTag, RedCircle} from '../kit/Overlay';
import {DIR, LABELS, PANELS, SENTENCES, SFX, type Panel} from '../episodes/cs002';
import {ComicFX, type FX, stepped} from '../kit/ComicFX';

export type PoseFrame = {file: string; at: number; impact?: boolean; shake?: number};
export type Circle = {at: number; cx: number; cy: number; r: number};
export type PoseManifest = {
  episode: string; panel: Panel['id']; sequence: string; duration: number; frames: PoseFrame[];
  circle?: Circle | null;
  fx?: FX[];  // comic effects for this panel (from the pose file's fx:), used when comic is on
};
// comic: the comic effects layer (bursts, action lines, impact frame, print finish) and camera stepped at 12 fps.
export type PoseShotProps = {manifest: PoseManifest; dir: string; audio?: boolean; comic?: boolean};

export const POSE_DEFAULT: PoseShotProps = {
  dir: `${DIR}/poses/P2_fight`, audio: true,
  manifest: {episode: 'CS-002', panel: 'P2', sequence: 'fight', duration: PANELS[1].end - PANELS[1].start,
    frames: [{file: 'k0.png', at: 0}], circle: null},
};

export const Poses: React.FC<{m: PoseManifest; dir: string; comic?: boolean}> = ({m, dir, comic}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const t = frame / fps;
  const tc = comic ? stepped(t) : t;  // camera time: stepped on twos in the comic look
  let i = 0;
  while (i < m.frames.length - 1 && m.frames[i + 1].at <= t) i++;
  const cur = m.frames[i];
  // camera shake after an impact or a heavy landing: decays over 0.3 s, seeded so every render matches
  let dx = 0;
  let dy = 0;
  for (const f of m.frames) {
    const amp = f.shake ?? (f.impact ? 0.035 : 0);
    const since = tc - f.at;
    if (amp > 0 && since >= 0 && since < 0.3) {
      const k = (1 - since / 0.3) * amp * 1080;
      const r = rng(Math.round(tc * 1000) * 7919 + Math.round(f.at * 1000));
      dx += (r() * 2 - 1) * k;
      dy += (r() * 2 - 1) * k;
    }
  }
  const push = interpolate(tc, [0, m.duration], [1.0, 1.05]);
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

const PanelAudio: React.FC<{p: Panel}> = ({p}) => {
  const {fps} = useVideoConfig();
  return (
    <>
      <Audio src={asset(`${DIR}/narration_${p.id}.wav`)} />
      {SFX.filter((s) => s.at >= p.start && s.at < p.end).map((s) => (
        <Sequence key={s.file + s.at} from={Math.round((s.at - p.start) * fps)}>
          <Audio src={asset(`${DIR}/${s.file}`)} volume={s.volume} />
        </Sequence>
      ))}
    </>
  );
};

// P2 keeps the approved "screen" layout: header, square frame, credit. Every other panel is full-frame art.
const Layout: React.FC<{m: PoseManifest; dir: string; comic?: boolean}> = ({m, dir, comic}) => {
  const c = m.circle;
  const fx = comic ? m.fx ?? [] : null;
  const circle = c ? <RedCircle cx={c.cx} cy={c.cy} r={c.r} from={c.at} /> : null;
  if (m.panel === 'P2') {
    return (
      <AbsoluteFill style={{background: 'linear-gradient(#3a3a3a, #161616)'}}>
        <Label x={0} y={60} center text={LABELS.screen} size={58} color="#ffffff" />
        <Label x={0} y={140} center text={LABELS.badge} size={34} color="#d9d9d9" />
        <div style={{position: 'absolute', left: 0, top: 300, width: 1080, height: 1080, overflow: 'hidden'}}>
          <Poses m={m} dir={dir} comic={comic} />
          {fx ? <ComicFX fx={fx} w={1080} h={1080} id={m.panel} /> : null}
          {circle}
        </div>
        <Label x={0} y={1560} center text={LABELS.badge} size={34} color="#d9d9d9" />
        <Label x={0} y={1820} center text={LABELS.credit} size={22} color="#bdbdbd" />
      </AbsoluteFill>
    );
  }
  return (
    <AbsoluteFill>
      <Poses m={m} dir={dir} comic={comic} />
      {fx ? <ComicFX fx={fx} w={1080} h={1920} id={m.panel} /> : null}
      {circle}
      {/* below the badge (y 40-100): at y 70 the two overlapped in CS-002 */}
      {m.panel === 'P3' ? <Label x={0} y={130} center text={LABELS.comic} size={44} color="#1d2430" /> : null}
      {m.panel === 'P3' ? <NameTag y={1240} text={LABELS.nameTag} /> : null}
      {m.panel === 'P4' ? <Label x={30} y={1820} text={LABELS.screen} size={36} color="#ffffff" /> : null}
      <Badge x={740} y={40} text={LABELS.badge} size={28} />
    </AbsoluteFill>
  );
};

const CAPTION_Y: Record<Panel['id'], number> = {P1: 1500, P2: 1405, P3: 1500, P4: 1500, P5: 1500};

export const PoseShot: React.FC<PoseShotProps> = ({manifest, dir, audio = true, comic = false}) => {
  const p = PANELS.find((x) => x.id === manifest.panel) ?? PANELS[1];
  const chunks = captionChunks(SENTENCES.filter((s) => s.start >= p.start - 0.05 && s.start < p.end)
    .map((s) => ({...s, start: s.start - p.start, end: s.end - p.start})), 7);
  return (
    <AbsoluteFill style={{fontFamily: FONT, background: '#111'}}>
      <Layout m={manifest} dir={dir} comic={comic} />
      <Captions chunks={chunks} y={() => CAPTION_Y[p.id]} />
      {audio ? <PanelAudio p={p} /> : null}
    </AbsoluteFill>
  );
};

// The whole Short: every panel's poses back to back, with the full approved narration and all sound effects.
export type StopMotionProps = {panels: {manifest: PoseManifest; dir: string}[]; comic?: boolean};
export const CS002StopMotion: React.FC<StopMotionProps> = ({panels, comic = false}) => {
  const {fps} = useVideoConfig();
  return (
    <AbsoluteFill style={{background: '#111', fontFamily: FONT}}>
      {panels.map(({manifest, dir}) => {
        const p = PANELS.find((x) => x.id === manifest.panel)!;
        return (
          <Sequence key={p.id} from={Math.round(p.start * fps)} durationInFrames={Math.round((p.end - p.start) * fps)}
            name={p.id}>
            <PoseShot manifest={manifest} dir={dir} audio={false} comic={comic} />
          </Sequence>
        );
      })}
      <Audio src={asset(`${DIR}/narration.wav`)} />
      {SFX.map((s) => (
        <Sequence key={s.file + s.at} from={Math.round(s.at * fps)} name={s.file}>
          <Audio src={asset(`${DIR}/${s.file}`)} volume={s.volume} />
        </Sequence>
      ))}
    </AbsoluteFill>
  );
};

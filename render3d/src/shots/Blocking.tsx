// Blocking stills (docs/STOP_MOTION.md · "3D blocking"): a scene set up in 3D with the cast models, rendered as plain
// stills at each pose time. The image model gets the still for the frame it draws and copies from it who is in the
// frame, where each person stands, their pose and the camera; the drawing itself stays in the house comic style.
// Stage files: assets/poses/stage/<CODE>_<PANEL>.json. Rendered by scripts/blocking.sh into build/render3d/blocking/.
import React from 'react';
import {AbsoluteFill, Freeze, useCurrentFrame, useVideoConfig} from 'remotion';
import {ThreeCanvas} from '@remotion/three';
import {MODELS, STUDENTS} from '../kit/assets';
import {CameraMove, type CamKey} from '../kit/Camera';
import {Character, type ClipCue, useCastFiles} from '../kit/Character';
import {Corridor} from '../kit/Corridor';
import {FrameSync} from '../kit/FrameSync';
import {InkRenderer} from '../kit/InkRenderer';
import {LOOKS} from '../kit/look';
import {clamp, lerp} from '../kit/rng';

const look = LOOKS.comic;

type V3 = [number, number, number];
/** A named cast member or a student; `moves` slides them across the floor (walking in), eased linearly. */
export type Figure = {
  who: string;              // peter | flash | kristen | student_a..h
  height?: number;
  pos: V3;
  ry?: number;              // facing: 0 = toward the camera, +π/2 = toward +x (screen right)
  timeline: ClipCue[];
  moves?: {at: number; pos: V3; ry?: number}[];
};
export type CrowdSpec = {
  kind: 'watch' | 'frozen' | 'cheer'; cheerAt?: number;
  center?: [number, number];   // x, z the ring faces
  radius?: [number, number];   // inner and outer ring
  arc?: [number, number];      // degrees: start and span (the camera side stays open)
  count?: number;
};
export type Stage = {duration: number; set?: boolean; background?: string; floor?: string; figures: Figure[]; crowd?: CrowdSpec;
  cam: CamKey[]};

const MODEL: Record<string, string> = {
  peter: MODELS.peter, flash: MODELS.flash, kristen: 'assets3d/cast/kristen.glb',
  ...Object.fromEntries('abcdefgh'.split('').map((k) => [`student_${k}`, `assets3d/cast/student_${k}.glb`])),
};
const HEIGHT: Record<string, number> = {peter: 1.7, flash: 1.8, kristen: 1.66};

function ring(c: CrowdSpec) {
  const n = c.count ?? 13;
  const [cx, cz] = c.center ?? [0, -0.2];
  const [r0, r1] = c.radius ?? [1.75, 2.05];
  const [a0, span] = c.arc ?? [70, 220];
  return Array.from({length: n}, (_, i) => {
    const a = ((a0 + i * (span / Math.max(1, n - 1))) * Math.PI) / 180;
    const r = i % 2 ? r1 : r0;
    const x = cx + r * Math.sin(a);
    const z = cz + r * Math.cos(a);
    return {x, z, ry: Math.atan2(cx - x, cz - z), model: STUDENTS[(i * 3) % STUDENTS.length],
      h: 1.6 + ((i * 7) % 5) * 0.045, i};
  });
}

function crowdTimeline(i: number, c: CrowdSpec): ClipCue[] {
  const jitter = ((i * 37) % 10) / 10;
  if (c.kind === 'frozen') return [{at: 0, clip: 'Idle_Loop', time: 0.3 + jitter}];
  const watch: ClipCue = {at: 0, clip: i % 3 ? 'Idle_Loop' : 'Idle_Talking_Loop', loop: true, speed: 0.85 + jitter * 0.3};
  if (c.kind === 'cheer') {
    const at = (c.cheerAt ?? 0) + jitter * 0.25;
    return [{at: 0, clip: 'Idle_Loop', time: 0.3 + jitter}, {at, clip: 'Yes', loop: true, speed: 0.9 + jitter * 0.3}];
  }
  return [watch];
}

function place(f: Figure, t: number): {pos: V3; ry: number} {
  const keys = [{at: 0, pos: f.pos, ry: f.ry ?? 0}, ...(f.moves ?? []).map((m) => ({at: m.at, pos: m.pos,
    ry: m.ry ?? f.ry ?? 0}))];
  let i = 0;
  while (i < keys.length - 1 && keys[i + 1].at <= t) i++;
  const a = keys[i];
  const b = keys[Math.min(i + 1, keys.length - 1)];
  const k = b === a ? 0 : clamp((t - a.at) / (b.at - a.at));
  return {pos: [lerp(a.pos[0], b.pos[0], k), lerp(a.pos[1], b.pos[1], k), lerp(a.pos[2], b.pos[2], k)],
    ry: lerp(a.ry, b.ry, k)};
}

/** times: the moments to render (seconds into the scene); frame N of this composition shows times[N]. */
export type BlockingProps = {stage: Stage; times: number[]};
export const BLOCKING_DEFAULT: BlockingProps = {stage: {duration: 1, figures: [
  {who: 'peter', pos: [0.45, 0, 0], ry: -Math.PI / 2, timeline: [{at: 0, clip: 'Idle_Loop', loop: true}]},
  {who: 'flash', pos: [-0.45, 0, 0], ry: Math.PI / 2, timeline: [{at: 0, clip: 'Idle_Loop', loop: true}]}],
  crowd: {kind: 'watch'}, cam: [{at: 0, pos: [0.15, 1.5, 5.4], look: [0, 1.15, -0.4], fov: 42}]}};

export const Blocking: React.FC<BlockingProps> = ({stage, times}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const at = Math.round((times[Math.min(frame, times.length - 1)] ?? 0) * fps);
  return <Freeze frame={at}><Scene stage={stage} /></Freeze>;
};

const Scene: React.FC<{stage: Stage}> = ({stage}) => {
  const frame = useCurrentFrame();  // the frozen scene time
  const {fps, width, height} = useVideoConfig();
  const t = frame / fps;
  const needed = [...new Set([...stage.figures.map((f) => MODEL[f.who]), ...(stage.crowd ? STUDENTS : [])])];
  for (const f of stage.figures) if (!MODEL[f.who]) throw new Error(`unknown figure "${f.who}"`);
  const files = useCastFiles(needed);
  if (!files) return null;
  return (
    <AbsoluteFill style={{background: stage.background ?? look.background}}>
      <ThreeCanvas width={width} height={height} flat gl={{antialias: true, preserveDrawingBuffer: true}}>
        <color attach="background" args={[stage.background ?? look.background]} />
        <ambientLight intensity={look.ambient.intensity} color={look.ambient.color} />
        <directionalLight position={[1.5, 4, 3]} intensity={look.key.intensity} color={look.key.color} />
        <directionalLight position={[-3, 2.5, -3]} intensity={look.fill.intensity} color={look.fill.color} />
        {stage.set === false ? (  // no hallway: a plain floor only, so no set colours reach the drawing
          <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0, 0]}>
            <planeGeometry args={[40, 40]} />
            <meshLambertMaterial color={stage.floor ?? '#cfcac0'} />
          </mesh>
        ) : <Corridor look={look} />}
        {stage.figures.map((f, i) => {
          const p = place(f, t);
          return <Character key={`f${i}`} files={files[MODEL[f.who]]} height={f.height ?? HEIGHT[f.who] ?? 1.68}
            toonSteps={look.toonSteps} rim={null} position={p.pos} rotationY={p.ry} timeline={f.timeline} />;
        })}
        {stage.crowd ? ring(stage.crowd).map((c) => (
          <Character key={`c${c.i}`} files={files[c.model]} height={c.h} toonSteps={look.toonSteps} rim={null}
            position={[c.x, 0, c.z]} rotationY={c.ry} timeline={crowdTimeline(c.i, stage.crowd!)} />
        )) : null}
        <CameraMove keys={stage.cam} />
        <InkRenderer outline={look.outline} thickness={look.outlineThickness} />
        <FrameSync />
      </ThreeCanvas>
    </AbsoluteFill>
  );
};


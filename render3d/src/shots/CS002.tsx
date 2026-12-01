// CS-002 in 3D: the whole Short (P1–P5, 43.5 s) with Kristen's approved narration, burned-in captions and the
// channel's panel layouts (labels, badge, red circle, split frame), in the bright comic look of the approved
// panels. Kristen appears as her approved artwork until her 3D model exists (owner's decision pending).
import React from 'react';
import {AbsoluteFill, Audio, Img, Sequence, useVideoConfig} from 'remotion';
import {ThreeCanvas} from '@remotion/three';
import {asset, MODELS, STUDENTS} from '../kit/assets';
import {CameraMove, type CamKey} from '../kit/Camera';
import {Character, type CharacterFiles, type ClipCue, useCastFiles} from '../kit/Character';
import {Corridor} from '../kit/Corridor';
import {FrameSync} from '../kit/FrameSync';
import {InkRenderer} from '../kit/InkRenderer';
import {LOOKS} from '../kit/look';
import {Badge, Captions, captionChunks, FONT, Label, NameTag, RedCircle} from '../kit/Overlay';
import {DIR, LABELS, PANELS, SENTENCES, SFX} from '../episodes/cs002';

const look = LOOKS.comic;
const FPS = 30;
const f = (s: number) => Math.round(s * FPS);
const MODEL_PATHS = [MODELS.peter, MODELS.flash, ...STUDENTS];

// --- one hallway shot --------------------------------------------------------------------------------------
type Fighter = {pos: [number, number, number]; ry: number; timeline: ClipCue[]};
type CrowdMood = {kind: 'watch' | 'frozen' | 'cheer'; cheerAt?: number};

const RING = Array.from({length: 13}, (_, i) => {
  const a = ((70 + i * (220 / 12)) * Math.PI) / 180; // leave the front (camera side) open
  const r = i % 2 ? 2.05 : 1.75;
  const x = r * Math.sin(a);
  const z = r * Math.cos(a) - 0.2;
  return {x, z, ry: Math.atan2(-x, -z), model: STUDENTS[(i * 3) % STUDENTS.length], h: 1.6 + ((i * 7) % 5) * 0.045};
});

function crowdTimeline(i: number, mood: CrowdMood): ClipCue[] {
  const jitter = ((i * 37) % 10) / 10;
  if (mood.kind === 'frozen') return [{at: 0, clip: 'Idle_Loop', loop: true, speed: 0.15}];
  const watch: ClipCue = {at: 0, clip: i % 3 ? 'Idle_Loop' : 'Idle_Talking_Loop', loop: true, speed: 0.85 + jitter * 0.3};
  if (mood.kind === 'cheer') {
    const at = (mood.cheerAt ?? 0) + jitter * 0.25;
    return [{at: 0, clip: 'Idle_Loop', loop: true, speed: 0.15}, {at, clip: 'Yes', loop: true, speed: 0.9 + jitter * 0.3}];
  }
  return [watch];
}

const HallShot: React.FC<{
  files: Record<string, CharacterFiles>; width: number; height: number; cam: CamKey[];
  peter?: Fighter; flash?: Fighter; crowd?: CrowdMood; shake?: {at: number; dur: number; amp: number}[];
  background?: string; set?: boolean;
}> = ({files, width, height, cam, peter, flash, crowd, shake, background = look.background, set = true}) => (
  <ThreeCanvas width={width} height={height} flat gl={{antialias: true, preserveDrawingBuffer: true}}>
    <color attach="background" args={[background]} />
    <ambientLight intensity={look.ambient.intensity} color={look.ambient.color} />
    <directionalLight position={[1.5, 4, 3]} intensity={look.key.intensity} color={look.key.color} />
    <directionalLight position={[-3, 2.5, -3]} intensity={look.fill.intensity} color={look.fill.color} />
    {set ? <Corridor look={look} /> : null}
    {flash ? <Character files={files[MODELS.flash]} height={1.8} toonSteps={look.toonSteps} rim={null}
      position={flash.pos} rotationY={flash.ry} timeline={flash.timeline} /> : null}
    {peter ? <Character files={files[MODELS.peter]} height={1.7} toonSteps={look.toonSteps} rim={null}
      position={peter.pos} rotationY={peter.ry} timeline={peter.timeline} /> : null}
    {crowd ? RING.map((c, i) => (
      <Character key={i} files={files[c.model]} height={c.h} toonSteps={look.toonSteps} rim={null}
        position={[c.x, 0, c.z]} rotationY={c.ry} timeline={crowdTimeline(i, crowd)} />
    )) : null}
    <CameraMove keys={cam} shake={shake} />
    <InkRenderer outline={look.outline} thickness={look.outlineThickness} />
    <FrameSync />
  </ThreeCanvas>
);

const FLASH_POS: [number, number, number] = [-0.45, 0, 0];
const PETER_POS: [number, number, number] = [0.45, 0, 0];
const FACE_RIGHT = Math.PI / 2;
const FACE_LEFT = -Math.PI / 2;
const DOWN: ClipCue[] = [{at: -10, clip: 'Death01'}]; // final frame of the fall: lying on the floor

// --- panels ----------------------------------------------------------------------------------------------------
const P1: React.FC<{files: Record<string, CharacterFiles>}> = ({files}) => (
  <AbsoluteFill>
    <HallShot files={files} width={1080} height={1920} crowd={{kind: 'watch'}}
      flash={{pos: FLASH_POS, ry: FACE_RIGHT, timeline: [{at: 0, clip: 'Idle_FoldArms_Loop', loop: true}]}}
      peter={{pos: PETER_POS, ry: FACE_LEFT, timeline: [{at: 0, clip: 'Idle_Loop', loop: true}]}}
      cam={[{at: 0, pos: [0.15, 1.5, 5.4], look: [0, 1.15, -0.4], fov: 42},
        {at: 8.7, pos: [0.05, 1.45, 4.3], look: [0, 1.15, -0.4], fov: 42}]} />
    {/* Kristen (approved artwork) until her 3D model exists */}
    <div style={{position: 'absolute', left: 40, top: 1380, width: 430, height: 430, border: '6px solid #111',
      borderRadius: 8, overflow: 'hidden', boxShadow: '0 8px 0 rgba(0,0,0,0.35)'}}>
      <Img src={asset(`${DIR}/kristen_portrait.png`)} style={{width: '100%', height: '100%', objectFit: 'cover',
        objectPosition: "50% 30%"}} />
    </div>
    <Badge x={740} y={40} text={LABELS.badge} size={30} />
  </AbsoluteFill>
);

// P2: the screen moment, framed square with header, badge and credit (same layout as the 2D panel).
const P2_T = {swing: 0.8, duck: 1.05, hook: 4.25, hit: 4.55, fall: 5.05, circle: 6.0};
const P2: React.FC<{files: Record<string, CharacterFiles>}> = ({files}) => (
  <AbsoluteFill style={{background: 'linear-gradient(#3a3a3a, #161616)'}}>
    <Label x={0} y={60} center text={LABELS.screen} size={58} color="#ffffff" />
    <Label x={0} y={140} center text={LABELS.badge} size={34} color="#d9d9d9" />
    <div style={{position: 'absolute', left: 0, top: 300, width: 1080, height: 1080}}>
      <HallShot files={files} width={1080} height={1080} crowd={{kind: 'watch'}}
        flash={{pos: FLASH_POS, ry: FACE_RIGHT, timeline: [
          {at: 0, clip: 'Idle_Loop', loop: true}, {at: P2_T.swing, clip: 'Punch_Cross'},
          {at: P2_T.hit, clip: 'Hit_Knockback'}, {at: P2_T.fall, clip: 'Death01'}]}}
        peter={{pos: PETER_POS, ry: FACE_LEFT, timeline: [
          {at: 0, clip: 'Idle_Loop', loop: true}, {at: P2_T.duck, clip: 'Crouch_Idle_Loop', loop: true},
          {at: P2_T.hook, clip: 'Melee_Hook'}, {at: P2_T.hit + 0.6, clip: 'Idle_Loop', loop: true}]}}
        cam={[{at: 0, pos: [1.15, 1.6, 3.7], look: [-0.05, 0.95, -0.2], fov: 44},
          {at: 7.3, pos: [0.95, 1.45, 3.1], look: [-0.2, 0.85, -0.2], fov: 44}]}
        shake={[{at: P2_T.hit, dur: 0.3, amp: 0.035}, {at: P2_T.fall + 0.8, dur: 0.25, amp: 0.02}]} />
      <RedCircle cx={300} cy={420} r={200} from={P2_T.circle} />
    </div>
    <Label x={0} y={1420} center text={LABELS.badge} size={34} color="#d9d9d9" />
    <Label x={0} y={1820} center text={LABELS.credit} size={22} color="#bdbdbd" />
  </AbsoluteFill>
);

// P3: comic evidence — Flash portrait on a plain background with a name tag.
const P3: React.FC<{files: Record<string, CharacterFiles>}> = ({files}) => (
  <AbsoluteFill style={{background: '#a9bccb'}}>
    <HallShot files={files} width={1080} height={1920} set={false} background="#a9bccb"
      flash={{pos: [0, 0, 0], ry: 0, timeline: [{at: 0, clip: 'Idle_Loop', loop: true, speed: 0.7}]}}
      cam={[{at: 0, pos: [0, 1.5, 1.55], look: [0, 1.45, 0], fov: 32},
        {at: 8.6, pos: [0, 1.52, 1.3], look: [0, 1.47, 0], fov: 32}]} />
    <Badge x={40} y={40} text={LABELS.badge} size={28} />
    <Label x={0} y={150} center text={LABELS.comic} size={44} color="#1d2430" />
    <NameTag y={1150} text={LABELS.nameTag} />
  </AbsoluteFill>
);

// P4: comparison reveal — stacked halves: frozen (top), cheering (bottom), red circle on the same cluster.
const P4_CHEER = 30.95 - PANELS[3].start;
const P4_CAM: CamKey[] = [{at: 0, pos: [0.35, 1.75, 4.3], look: [0, 0.85, -0.6], fov: 46},
  {at: 9, pos: [0.3, 1.7, 4.0], look: [0, 0.85, -0.6], fov: 46}];
const P4_PUSH: CamKey[] = [P4_CAM[0], {at: 7.0, pos: [0.33, 1.73, 4.15], look: [0, 0.85, -0.6], fov: 46},
  {at: 9, pos: [0.25, 1.55, 2.9], look: [-0.2, 0.95, -0.8], fov: 46}];
const P4: React.FC<{files: Record<string, CharacterFiles>}> = ({files}) => {
  const half = (cam: CamKey[], crowd: CrowdMood) => (
    <HallShot files={files} width={1080} height={920} crowd={crowd} cam={cam}
      flash={{pos: [-0.35, 0, 0.1], ry: FACE_RIGHT, timeline: DOWN}}
      peter={{pos: [0.75, 0, 0.2], ry: FACE_LEFT, timeline: [{at: 0, clip: 'Idle_Loop', loop: true}]}} />
  );
  const tags = (
    <>
      <Label x={22} y={872} text={LABELS.screen} size={26} color="#1d1d1d" />
      <Badge x={760} y={862} text={LABELS.badge} size={22} />
    </>
  );
  return (
    <AbsoluteFill style={{background: '#d8d0bf'}}>
      <div style={{position: 'absolute', left: 0, top: 20, width: 1080, height: 920, overflow: 'hidden'}}>
        {half(P4_CAM, {kind: 'frozen'})}
        <RedCircle cx={760} cy={360} r={150} from={0.4} />
        {tags}
      </div>
      <div style={{position: 'absolute', left: 0, top: 980, width: 1080, height: 920, overflow: 'hidden'}}>
        {half(P4_PUSH, {kind: 'cheer', cheerAt: P4_CHEER})}
        <RedCircle cx={760} cy={360} r={150} from={0.4} />
        {tags}
      </div>
    </AbsoluteFill>
  );
};

// P5: character payoff — three stacked comic frames.
const P5: React.FC<{files: Record<string, CharacterFiles>}> = ({files}) => {
  const frame = (top: number, child: React.ReactNode) => (
    <div style={{position: 'absolute', left: 14, top, width: 1052, height: 610, border: '6px solid #111',
      overflow: 'hidden', background: '#111'}}>{child}</div>
  );
  const peter = {pos: [0, 0, 0] as [number, number, number], ry: 0,
    timeline: [{at: 0, clip: 'Idle_Loop', loop: true, speed: 0.8}] as ClipCue[]};
  return (
    <AbsoluteFill style={{background: '#f4efe4'}}>
      {frame(14, <Img src={asset(`${DIR}/kristen_glasses.png`)} style={{width: '100%', height: '100%',
        objectFit: 'cover', objectPosition: '50% 25%'}} />)}
      {frame(654, <HallShot files={files} width={1040} height={598} peter={peter} crowd={{kind: 'watch'}}
        cam={[{at: 0, pos: [0.25, 1.45, 2.3], look: [0, 1.25, 0], fov: 34},
          {at: 10, pos: [0.2, 1.45, 2.0], look: [0, 1.28, 0], fov: 34}]} />)}
      {frame(1294, <HallShot files={files} width={1040} height={598} peter={peter} crowd={{kind: 'watch'}}
        cam={[{at: 0, pos: [0.1, 1.55, 1.0], look: [0, 1.52, 0], fov: 30},
          {at: 10, pos: [0.08, 1.56, 0.85], look: [0, 1.53, 0], fov: 30}]} />)}
      <Badge x={780} y={30} text={LABELS.badge} size={24} />
    </AbsoluteFill>
  );
};

// --- the Short -------------------------------------------------------------------------------------------------
const CHUNKS = captionChunks(SENTENCES, 7);
const captionY = (t: number) => {
  if (t >= PANELS[1].start && t < PANELS[1].end) return 1180; // inside P2's frame
  if (t >= PANELS[3].start && t < PANELS[3].end) return 820;
  if (t >= PANELS[4].start) return 1150;
  return 1290;
};

export const CS002: React.FC = () => {
  const {width, height} = useVideoConfig();
  const files = useCastFiles(MODEL_PATHS);
  const bg = '#dfe6ea';
  if (!files) return <AbsoluteFill style={{backgroundColor: bg}} />;
  const P = [P1, P2, P3, P4, P5];
  return (
    <AbsoluteFill style={{backgroundColor: bg, width, height, fontFamily: FONT}}>
      {PANELS.map((p, i) => {
        const Comp = P[i];
        return (
          <Sequence key={p.id} from={f(p.start)} durationInFrames={f(p.end) - f(p.start)} name={p.id}>
            <Comp files={files} />
          </Sequence>
        );
      })}
      <Captions chunks={CHUNKS} y={captionY} />
      <Audio src={asset(`${DIR}/narration.wav`)} />
      {SFX.map((s) => (
        <Sequence key={s.file + s.at} from={f(s.at)} name={s.file}>
          <Audio src={asset(`${DIR}/${s.file}`)} volume={s.volume} />
        </Sequence>
      ))}
    </AbsoluteFill>
  );
};

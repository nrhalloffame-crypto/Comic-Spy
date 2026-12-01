// CS-002 preview: the hallway face-off. Flash swings, Peter ducks under it and answers with a hook, Flash goes
// down, the hallway reacts. Four camera shots, noir ink look indoors. Characters are the 3D cast files
// (assets3d/cast); the crowd is ink silhouettes (comic-noir style) so they never pull focus.
import React from 'react';
import {AbsoluteFill, useVideoConfig} from 'remotion';
import {ThreeCanvas} from '@remotion/three';
import {CameraMove, type CamKey} from '../kit/Camera';
import {Character, type ClipCue, useCharacterFiles} from '../kit/Character';
import {FrameSync} from '../kit/FrameSync';
import {Hallway} from '../kit/Hallway';
import {InkRenderer} from '../kit/InkRenderer';
import {look as pickLook} from '../kit/look';
import {MODELS} from '../kit/assets';

export type FaceOffProps = {look?: string; seconds: number};

export const FACE_OFF_SECONDS = 8;

// Timeline (seconds). One place to tune timing after looking at contact sheets.
export const T = {
  swing: 1.5, // Flash throws Punch_Cross
  duck: 1.72, // Peter ducks under it
  hook: 2.25, // Peter answers with Melee_Hook
  hit: 2.55, // contact: Flash is knocked back
  fall: 3.05, // Flash goes down
  react: 3.2, // the crowd reacts
};

const FLASH: ClipCue[] = [
  {at: 0, clip: 'Idle_FoldArms_Loop', loop: true},
  {at: 1.0, clip: 'Idle_Loop', loop: true},
  {at: T.swing, clip: 'Punch_Cross'},
  {at: T.hit, clip: 'Hit_Knockback'},
  {at: T.fall, clip: 'Death01'},
];

const PETER: ClipCue[] = [
  {at: 0, clip: 'Idle_Loop', loop: true},
  {at: T.duck, clip: 'Crouch_Idle_Loop', loop: true},
  {at: T.hook, clip: 'Melee_Hook'},
  {at: T.hit + 0.6, clip: 'Idle_Loop', loop: true},
];

const crowd = (talk: number, cheer: number): ClipCue[] => [
  {at: 0, clip: 'Idle_Talking_Loop', loop: true, speed: 0.9 + talk * 0.2},
  {at: T.react + cheer, clip: 'Yes', loop: true},
];

// Camera: cuts are two keys a millisecond apart. Fighters stand on the x axis facing each other.
const CAM: CamKey[] = [
  // 1 · wide two-shot, slow push
  {at: 0, pos: [0.2, 1.45, 4.6], look: [0, 1.15, 0], fov: 38},
  {at: T.swing - 0.001, pos: [0.15, 1.4, 3.9], look: [0, 1.15, 0], fov: 38},
  // 2 · low angle on the swing and the duck
  {at: T.swing, pos: [1.6, 0.75, 2.1], look: [-0.1, 1.15, 0], fov: 40},
  {at: T.hit - 0.001, pos: [1.35, 0.8, 1.8], look: [-0.15, 1.1, 0], fov: 40},
  // 3 · three-quarter on Flash taking the hit and going down (Peter in the foreground)
  {at: T.hit, pos: [2.2, 1.55, 2.4], look: [-0.45, 0.95, 0], fov: 40},
  {at: T.react + 1.3 - 0.001, pos: [1.9, 1.3, 2.3], look: [-0.7, 0.55, 0], fov: 40},
  // 4 · wide on the crowd's reaction, Flash down on the floor, slow drift
  {at: T.react + 1.3, pos: [-0.75, 1.75, 5.0], look: [-0.3, 0.85, -0.5], fov: 48},
  {at: FACE_OFF_SECONDS, pos: [-0.3, 1.65, 4.6], look: [-0.25, 0.85, -0.5], fov: 48},
];

const CROWD: {x: number; z: number; ry: number; female: boolean; h: number}[] = [
  {x: -2.4, z: -1.4, ry: 0.5, female: true, h: 1.62},
  {x: -1.7, z: -1.6, ry: 0.3, female: false, h: 1.74},
  {x: -0.9, z: -1.75, ry: 0.15, female: true, h: 1.6},
  {x: 0.9, z: -1.7, ry: -0.2, female: false, h: 1.78},
  {x: 1.7, z: -1.55, ry: -0.35, female: true, h: 1.64},
  {x: 2.5, z: -1.35, ry: -0.55, female: false, h: 1.72},
];

export const FaceOff: React.FC<FaceOffProps> = (props) => {
  const {width, height} = useVideoConfig();
  const base = pickLook(props.look ?? 'noir');
  // Indoors: keep the ink, rim light and hard bands; no rain, fog or street lamp.
  const look = {...base, rain: false, fog: false, glow: false, background: '#e6dcc4'};
  const peter = useCharacterFiles(MODELS.peter);
  const flash = useCharacterFiles(MODELS.flash);
  const male = useCharacterFiles(MODELS.baseMale);
  const female = useCharacterFiles(MODELS.baseFemale);
  if (!peter || !flash || !male || !female) return <AbsoluteFill style={{backgroundColor: look.background}} />;
  return (
    <AbsoluteFill style={{backgroundColor: look.background}}>
      <ThreeCanvas width={width} height={height} flat gl={{antialias: true, preserveDrawingBuffer: true}}>
        <color attach="background" args={[look.background]} />
        <ambientLight intensity={0.62} color="#dfe6f2" />
        <directionalLight position={[1.5, 4, 3]} intensity={1.35} color="#fff3df" />
        <directionalLight position={[-3, 2.5, -3]} intensity={0.55} color="#9fb6e8" />
        <Hallway look={look} />
        <Character files={flash} height={1.8} toonSteps={look.toonSteps} rim={look.rim} tint={0.95}
          position={[-0.42, 0, 0]} rotationY={Math.PI / 2} timeline={FLASH} />
        <Character files={peter} height={1.7} toonSteps={look.toonSteps} rim={look.rim} tint={0.95}
          position={[0.42, 0, 0]} rotationY={-Math.PI / 2} timeline={PETER} />
        {CROWD.map((c, i) => (
          <Character key={i} files={c.female ? female : male} height={c.h} toonSteps={look.toonSteps}
            colors={{'': '#1c2029'}} rim={null} position={[c.x, 0, c.z]} rotationY={c.ry}
            timeline={crowd(i / CROWD.length, 0.08 * ((i * 3) % CROWD.length))} />
        ))}
        <CameraMove keys={CAM} shake={[{at: T.hit, dur: 0.3, amp: 0.04}, {at: T.fall + 0.55, dur: 0.25, amp: 0.025}]} />
        <InkRenderer outline={look.outline} thickness={look.outlineThickness} />
        <FrameSync />
      </ThreeCanvas>
    </AbsoluteFill>
  );
};

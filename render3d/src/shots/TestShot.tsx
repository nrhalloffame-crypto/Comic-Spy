// Stage 0/1 test shot: one Quaternius base body on the noir street throws Punch_Cross, with a camera
// push-in and a small shake on impact. Used by scripts/render3d.sh selftest and grid.
import React from 'react';
import {AbsoluteFill, useVideoConfig} from 'remotion';
import {ThreeCanvas} from '@remotion/three';
import {Rain} from '../kit/Atmosphere';
import {CameraMove} from '../kit/Camera';
import {Character, useCharacterFiles} from '../kit/Character';
import {FrameSync} from '../kit/FrameSync';
import {InkRenderer} from '../kit/InkRenderer';
import {look as pickLook} from '../kit/look';
import {MODELS} from '../kit/assets';
import {Street} from '../kit/Street';

export type TestShotProps = {look: string; seconds: number; facing?: number; model?: string; height?: number};

export const TestShot: React.FC<TestShotProps> = (props) => {
  const {width, height} = useVideoConfig();
  const look = pickLook(props.look);
  const hero = useCharacterFiles(props.model ?? MODELS.baseMale); // loaded before the canvas mounts
  if (!hero) return <AbsoluteFill style={{backgroundColor: look.background}} />;
  return (
    <AbsoluteFill style={{backgroundColor: look.background}}>
      <ThreeCanvas width={width} height={height} flat gl={{antialias: true, preserveDrawingBuffer: true}}>
        <color attach="background" args={[look.background]} />
        {look.fog ? <fog attach="fog" args={[look.background, 5, 15]} /> : null}
        <ambientLight intensity={look.ambient.intensity} color={look.ambient.color} />
        <directionalLight position={[3, 5, 2]} intensity={look.key.intensity} color={look.key.color} />
        <directionalLight position={[-3, 3, -4]} intensity={look.fill.intensity} color={look.fill.color} />
        <Street look={look} />
        <Character
          files={hero}
          height={props.height}
          toonSteps={look.toonSteps}
          tint={look.characterTint}
          rim={look.rim}
          rotationY={props.facing ?? 0.35}
          timeline={[
            {at: 0, clip: 'Idle_Loop', loop: true},
            {at: 1.2, clip: 'Punch_Cross'},
            {at: 2.4, clip: 'Idle_Loop', loop: true},
          ]}
        />
        {look.rain ? <Rain /> : null}
        <CameraMove
          keys={[
            {at: 0, pos: [0.7, 1.5, 4.8], look: [0, 1.05, 0], fov: 36},
            {at: props.seconds, pos: [0.35, 1.45, 3.7], look: [0, 1.1, 0], fov: 34},
          ]}
          shake={[{at: 1.55, dur: 0.35, amp: 0.035}]}
        />
        <InkRenderer outline={look.outline} thickness={look.outlineThickness} />
        <FrameSync />
      </ThreeCanvas>
    </AbsoluteFill>
  );
};

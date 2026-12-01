// Cast approval view: one character on a plain backdrop, turned to `angle` degrees, in the chosen look.
// scripts/cast3d.sh turnaround renders 0/90/180/270 side by side for the owner to approve (Phase 2b).
import React from 'react';
import {AbsoluteFill, useVideoConfig} from 'remotion';
import {ThreeCanvas} from '@remotion/three';
import {CameraMove} from '../kit/Camera';
import {Character, useCharacterFiles} from '../kit/Character';
import {FrameSync} from '../kit/FrameSync';
import {InkRenderer} from '../kit/InkRenderer';
import {look as pickLook} from '../kit/look';
import {toonMaterial} from '../kit/toon';

export type TurnaroundProps = {model: string; height: number; angle: number; look: string; clip?: string};

export const Turnaround: React.FC<TurnaroundProps> = (props) => {
  const {width, height} = useVideoConfig();
  const look = pickLook(props.look);
  const files = useCharacterFiles(props.model);
  const floor = React.useMemo(() => toonMaterial('#262c38', look.toonSteps), [look.toonSteps]);
  const bg = '#3a4254';
  if (!files) return <AbsoluteFill style={{backgroundColor: bg}} />;
  const eye = props.height * 0.55;
  return (
    <AbsoluteFill style={{backgroundColor: bg}}>
      <ThreeCanvas width={width} height={height} flat gl={{antialias: true, preserveDrawingBuffer: true}}>
        <color attach="background" args={[bg]} />
        <ambientLight intensity={look.ambient.intensity + 0.25} color={look.ambient.color} />
        <directionalLight position={[2, 4, 3]} intensity={look.key.intensity + 0.3} color={look.key.color} />
        <directionalLight position={[-3, 3, -3]} intensity={look.fill.intensity} color={look.fill.color} />
        <mesh material={floor} rotation={[-Math.PI / 2, 0, 0]}>
          <circleGeometry args={[1.1, 48]} />
        </mesh>
        <Character
          files={files}
          height={props.height}
          toonSteps={look.toonSteps}
          tint={Math.max(look.characterTint, 0.85)}
          rim={look.rim}
          rotationY={(props.angle * Math.PI) / 180}
          timeline={[{at: 0, clip: props.clip ?? 'Idle_Loop', loop: true}]}
        />
        <CameraMove keys={[{at: 0, pos: [0, eye, 4.3], look: [0, eye - 0.05, 0], fov: 30}]} />
        <InkRenderer outline={look.outline} thickness={look.outlineThickness} />
        <FrameSync />
      </ThreeCanvas>
    </AbsoluteFill>
  );
};

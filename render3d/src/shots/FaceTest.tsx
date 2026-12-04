// Face test (docs/3D_PIPELINE.md · "Faces"): head close-ups of the cartoon faces, one cell per frame, so the
// owner can approve expressions and mouth shapes before any episode uses them. scripts/facetest.sh renders it.
import React from 'react';
import {AbsoluteFill, useCurrentFrame} from 'remotion';
import {ThreeCanvas} from '@remotion/three';
import {CameraMove} from '../kit/Camera';
import {Character, useCastFiles} from '../kit/Character';
import type {Expression, Viseme} from '../kit/face';
import {FrameSync} from '../kit/FrameSync';
import {InkRenderer} from '../kit/InkRenderer';
import {LOOKS} from '../kit/look';

const look = LOOKS.comic;
const MODEL: Record<string, string> = {
  peter: 'assets3d/cast/peter_parker.glb', flash: 'assets3d/cast/flash_thompson.glb',
  kristen: 'assets3d/cast/kristen.glb',
};
const HEIGHT: Record<string, number> = {peter: 1.7, flash: 1.8, kristen: 1.62};

export type FaceCell = {who: string; expr?: Expression; viseme?: Viseme; angle?: number};
export type FaceTestProps = {cells: FaceCell[]};
export const FACETEST_DEFAULT: FaceTestProps = {cells: [{who: 'peter'}]};

export const FaceTest: React.FC<FaceTestProps> = ({cells}) => {
  const frame = useCurrentFrame();
  const cell = cells[Math.min(frame, cells.length - 1)];
  const files = useCastFiles([...new Set(cells.map((c) => MODEL[c.who]))]);
  if (!files) return null;
  const h = HEIGHT[cell.who] ?? 1.7;
  const head = h * 0.925;
  const a = ((cell.angle ?? 0) * Math.PI) / 180;
  const d = 0.78;
  return (
    <AbsoluteFill style={{background: '#ece8df'}}>
      <ThreeCanvas width={1080} height={1080} flat gl={{antialias: true, preserveDrawingBuffer: true}}>
        <color attach="background" args={['#ece8df']} />
        <ambientLight intensity={look.ambient.intensity} color={look.ambient.color} />
        <directionalLight position={[1.2, 2.6, 3]} intensity={look.key.intensity} color={look.key.color} />
        <directionalLight position={[-2, 1.5, 1]} intensity={look.fill.intensity} color={look.fill.color} />
        <Character key={`${frame}`} files={files[MODEL[cell.who]]} height={h} toonSteps={look.toonSteps}
          rim={null} position={[0, 0, 0]} rotationY={0}
          timeline={[{at: 0, clip: 'Idle_Loop', time: 0.4}]}
          face={{expr: cell.expr ? [{at: 0, name: cell.expr}] : [],
            visemes: cell.viseme ? [{at: 0, v: cell.viseme}] : [],
            blink: false}} />
        <CameraMove keys={[{at: 0, pos: [Math.sin(a) * d, head + 0.01, Math.cos(a) * d], look: [0, head - 0.03, 0],
          fov: 24}]} />
        <InkRenderer outline={look.outline} thickness={look.outlineThickness} />
        <FrameSync />
      </ThreeCanvas>
    </AbsoluteFill>
  );
};

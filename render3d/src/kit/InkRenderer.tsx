// Takes over drawing (useFrame priority 1) so the ink-outline pass can run: Three's OutlineEffect
// draws every mesh a second time, inflated along its normals in black, behind the toon colours.
// It handles skinned (animated) meshes, so characters keep clean outlines while they move.
import React, {useMemo} from 'react';
import {useFrame, useThree} from '@react-three/fiber';
import {OutlineEffect} from 'three/examples/jsm/effects/OutlineEffect.js';
import {renderGate} from './renderGate';

export const InkRenderer: React.FC<{outline: boolean; thickness: number}> = ({outline, thickness}) => {
  const gl = useThree((s) => s.gl);
  const effect = useMemo(
    () => new OutlineEffect(gl, {defaultThickness: thickness, defaultColor: [0.02, 0.02, 0.03], defaultAlpha: 1}),
    [gl, thickness],
  );
  useFrame(({scene, camera}) => {
    if (!renderGate.open) return; // skip the extra advance from ThreeCanvas; FrameSync draws once
    if (outline) effect.render(scene, camera);
    else gl.render(scene, camera);
  }, 1);
  return null;
};

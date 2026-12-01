// Camera moves (every shot moves: style rule from the GrowKaz review). Keyframes are positions and
// look-at targets at times in seconds; values between are eased. Optional shake for impacts.
import React, {useLayoutEffect} from 'react';
import * as THREE from 'three';
import {useThree} from '@react-three/fiber';
import {useCurrentFrame, useVideoConfig} from 'remotion';
import {clamp, easeInOut, lerp} from './rng';

export type CamKey = {at: number; pos: [number, number, number]; look: [number, number, number]; fov?: number};

function sample(keys: CamKey[], t: number): {pos: THREE.Vector3; look: THREE.Vector3; fov: number} {
  let i = 0;
  while (i < keys.length - 1 && keys[i + 1].at <= t) i++;
  const a = keys[i];
  const b = keys[Math.min(i + 1, keys.length - 1)];
  const k = b === a ? 0 : easeInOut(clamp((t - a.at) / (b.at - a.at)));
  const v = (p: [number, number, number], q: [number, number, number]) =>
    new THREE.Vector3(lerp(p[0], q[0], k), lerp(p[1], q[1], k), lerp(p[2], q[2], k));
  return {pos: v(a.pos, b.pos), look: v(a.look, b.look), fov: lerp(a.fov ?? 35, b.fov ?? a.fov ?? 35, k)};
}

export const CameraMove: React.FC<{keys: CamKey[]; shake?: {at: number; dur: number; amp: number}[]}> = ({keys, shake}) => {
  const camera = useThree((s) => s.camera) as THREE.PerspectiveCamera;
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  useLayoutEffect(() => {
    const t = frame / fps;
    const {pos, look, fov} = sample(keys, t);
    for (const s of shake ?? []) {
      const k = (t - s.at) / s.dur;
      if (k >= 0 && k < 1) {
        const fall = (1 - k) * s.amp;
        pos.x += Math.sin(t * 91.7) * fall;
        pos.y += Math.sin(t * 73.3 + 1.3) * fall;
      }
    }
    camera.position.copy(pos);
    camera.fov = fov;
    camera.near = 0.05;
    camera.far = 80;
    camera.updateProjectionMatrix();
    camera.lookAt(look);
  }, [camera, frame, fps, keys, shake]);
  return null;
};

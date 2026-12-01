// Noir atmosphere: rain streaks and lamp glow. Both are pure functions of the frame number.
import React, {useLayoutEffect, useMemo, useRef} from 'react';
import * as THREE from 'three';
import {useCurrentFrame, useVideoConfig} from 'remotion';
import {rng} from './rng';

export const Rain: React.FC<{count?: number; area?: [number, number, number]; center?: [number, number, number]; seed?: number}> = ({
  count = 1400,
  area = [9, 7, 7],
  center = [0, 3.2, 0],
  seed = 7,
}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const ref = useRef<THREE.InstancedMesh>(null);
  const drops = useMemo(() => {
    const r = rng(seed);
    return Array.from({length: count}, () => ({
      x: (r() - 0.5) * area[0],
      y: r() * area[1],
      z: (r() - 0.5) * area[2],
      speed: 7 + r() * 4, // metres per second
      len: 0.25 + r() * 0.25,
    }));
  }, [count, area, seed]);
  const geo = useMemo(() => new THREE.BoxGeometry(0.006, 1, 0.006), []);
  const mat = useMemo(
    () => {
      const m = new THREE.MeshBasicMaterial({color: '#9fb4d6', transparent: true, opacity: 0.38, depthWrite: false});
      m.userData.outlineParameters = {visible: false}; // no ink lines on rain
      return m;
    },
    [],
  );
  useLayoutEffect(() => {
    const mesh = ref.current;
    if (!mesh) return;
    const t = frame / fps;
    const m = new THREE.Matrix4();
    const q = new THREE.Quaternion().setFromEuler(new THREE.Euler(0, 0, 0.12)); // slight wind slant
    const s = new THREE.Vector3();
    const p = new THREE.Vector3();
    drops.forEach((d, i) => {
      const y = (((d.y - d.speed * t) % area[1]) + area[1]) % area[1];
      p.set(center[0] + d.x, center[1] - area[1] / 2 + y, center[2] + d.z);
      s.set(1, d.len, 1);
      m.compose(p, q, s);
      mesh.setMatrixAt(i, m);
    });
    mesh.instanceMatrix.needsUpdate = true;
  }, [frame, fps, drops, area, center]);
  return <instancedMesh ref={ref} args={[geo, mat, count]} frustumCulled={false} />;
};

function glowTexture(color: string): THREE.CanvasTexture {
  const c = document.createElement('canvas');
  c.width = c.height = 128;
  const g = c.getContext('2d')!;
  const grad = g.createRadialGradient(64, 64, 0, 64, 64, 64);
  // Soft falloff: a bright core and a faint halo, so the lamp glows without blowing out the frame.
  grad.addColorStop(0, color + 'dd');
  grad.addColorStop(0.12, color + '88');
  grad.addColorStop(0.4, color + '22');
  grad.addColorStop(1, color + '00');
  g.fillStyle = grad;
  g.fillRect(0, 0, 128, 128);
  const tex = new THREE.CanvasTexture(c);
  tex.needsUpdate = true;
  return tex;
}

export const Glow: React.FC<{position: [number, number, number]; size?: number; color?: string}> = ({
  position,
  size = 1.1,
  color = '#ffc56b',
}) => {
  const material = useMemo(
    () => {
      const m = new THREE.SpriteMaterial({
        map: glowTexture(color),
        blending: THREE.AdditiveBlending,
        depthWrite: false,
        transparent: true,
        opacity: 0.75,
      });
      m.userData.outlineParameters = {visible: false}; // light, not an object: no ink line
      return m;
    },
    [color],
  );
  return <sprite position={position} scale={[size, size, 1]} material={material} />;
};

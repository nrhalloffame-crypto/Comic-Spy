// A reusable noir street set: wet road, kerb, brick wall with lit windows, a street lamp.
// Flat toon colours only; the look (outline, fog, glow) comes from the Look settings.
import React, {useMemo} from 'react';
import * as THREE from 'three';
import {Glow} from './Atmosphere';
import type {Look} from './look';
import {toonMaterial} from './toon';

export const Street: React.FC<{look: Look}> = ({look}) => {
  const m = useMemo(
    () => ({
      road: toonMaterial('#1b2230', look.toonSteps),
      kerb: toonMaterial('#3a4252', look.toonSteps),
      wall: toonMaterial('#4a2f2c', look.toonSteps),
      trim: toonMaterial('#2a1c1b', look.toonSteps),
      window: new THREE.MeshBasicMaterial({color: '#f2b25c'}),
      windowDark: toonMaterial('#151a24', look.toonSteps),
      pole: toonMaterial('#20242c', look.toonSteps),
      bulb: new THREE.MeshBasicMaterial({color: '#ffe2a8'}),
    }),
    [look.toonSteps],
  );
  const windows: [number, number, boolean][] = [
    [-3.2, 2.6, true], [-1.6, 2.6, false], [0, 2.6, true], [1.6, 2.6, true], [3.2, 2.6, false],
    [-3.2, 4.4, false], [-1.6, 4.4, true], [0, 4.4, false], [1.6, 4.4, true], [3.2, 4.4, true],
  ];
  return (
    <group>
      <mesh material={m.road} rotation={[-Math.PI / 2, 0, 0]} position={[0, 0, 2]}>
        <planeGeometry args={[30, 20]} />
      </mesh>
      <mesh material={m.kerb} position={[0, 0.08, -2.2]}>
        <boxGeometry args={[30, 0.16, 1.4]} />
      </mesh>
      <mesh material={m.wall} position={[0, 3, -3.1]}>
        <boxGeometry args={[30, 6, 0.4]} />
      </mesh>
      <mesh material={m.trim} position={[0, 1.1, -2.88]}>
        <boxGeometry args={[30, 0.18, 0.06]} />
      </mesh>
      {windows.map(([x, y, lit], i) => (
        <mesh key={i} material={lit ? m.window : m.windowDark} position={[x, y, -2.88]}>
          <boxGeometry args={[0.9, 1.2, 0.04]} />
        </mesh>
      ))}
      <mesh material={m.pole} position={[1.45, 1.5, -1.6]}>
        <cylinderGeometry args={[0.05, 0.07, 3.0, 12]} />
      </mesh>
      <mesh material={m.pole} position={[1.15, 3.0, -1.6]} rotation={[0, 0, Math.PI / 2]}>
        <cylinderGeometry args={[0.035, 0.035, 0.6, 8]} />
      </mesh>
      <mesh material={m.bulb} position={[0.88, 2.88, -1.6]}>
        <sphereGeometry args={[0.09, 16, 12]} />
      </mesh>
      {look.glow ? <Glow position={[0.88, 2.88, -1.55]} size={1.8} /> : null}
      <pointLight position={[0.88, 2.75, -1.4]} intensity={look.glow ? 14 : 6} distance={9} decay={1.6} color="#ffc98a" />
    </group>
  );
};

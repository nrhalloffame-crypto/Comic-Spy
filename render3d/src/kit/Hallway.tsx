// A reusable high-school hallway: polished floor, a long row of lockers, cream upper wall with a trim line,
// ceiling light panels. Flat toon colours; the Look adds ink lines and rim light.
import React, {useMemo} from 'react';
import * as THREE from 'three';
import type {Look} from './look';
import {toonMaterial} from './toon';

export const Hallway: React.FC<{look: Look; lockers?: string[]}> = ({look, lockers = ['#2f5a8a', '#2a5280']}) => {
  const s = look.toonSteps;
  const m = useMemo(
    () => ({
      floor: toonMaterial('#b9a27c', s),
      stripe: toonMaterial('#8f7a5a', s),
      wall: toonMaterial('#e6dcc4', s),
      trim: toonMaterial('#7a2f2f', s),
      lockers: lockers.map((c) => toonMaterial(c, s)),
      vent: toonMaterial('#1d324c', s),
      handle: toonMaterial('#c9ccd2', s),
      ceiling: toonMaterial('#d9d4c6', s),
      light: new THREE.MeshBasicMaterial({color: '#fff6df'}),
      board: toonMaterial('#3d5a3f', s),
      boardFrame: toonMaterial('#8a6a45', s),
    }),
    [s, lockers],
  );
  const lockerW = 0.42;
  const xs = Array.from({length: 26}, (_, i) => -5.25 + i * lockerW);
  return (
    <group>
      <mesh material={m.floor} rotation={[-Math.PI / 2, 0, 0]} position={[0, 0, 1]}>
        <planeGeometry args={[14, 10]} />
      </mesh>
      {[-1.2, 0.6, 2.4].map((z) => (
        <mesh key={z} material={m.stripe} rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.002, z]}>
          <planeGeometry args={[14, 0.06]} />
        </mesh>
      ))}
      {/* back wall: lockers below, cream wall above, maroon trim (school colours) */}
      <mesh material={m.wall} position={[0, 2.2, -2.45]}>
        <boxGeometry args={[14, 4.4, 0.1]} />
      </mesh>
      <mesh material={m.trim} position={[0, 1.95, -2.36]}>
        <boxGeometry args={[14, 0.1, 0.06]} />
      </mesh>
      {xs.map((x, i) => (
        <group key={i} position={[x, 0, -2.2]}>
          <mesh material={m.lockers[i % m.lockers.length]} position={[0, 0.92, 0]}>
            <boxGeometry args={[lockerW - 0.02, 1.8, 0.4]} />
          </mesh>
          {[1.62, 1.55, 1.48].map((y) => (
            <mesh key={y} material={m.vent} position={[0, y, 0.205]}>
              <boxGeometry args={[0.22, 0.02, 0.01]} />
            </mesh>
          ))}
          <mesh material={m.handle} position={[0.13, 1.0, 0.21]}>
            <boxGeometry args={[0.03, 0.12, 0.02]} />
          </mesh>
        </group>
      ))}
      {/* notice board on the wall above the lockers */}
      <mesh material={m.boardFrame} position={[1.6, 2.55, -2.38]}>
        <boxGeometry args={[1.3, 0.8, 0.04]} />
      </mesh>
      <mesh material={m.board} position={[1.6, 2.55, -2.355]}>
        <boxGeometry args={[1.18, 0.68, 0.02]} />
      </mesh>
      {/* ceiling with light panels */}
      <mesh material={m.ceiling} rotation={[Math.PI / 2, 0, 0]} position={[0, 3.2, 1]}>
        <planeGeometry args={[14, 10]} />
      </mesh>
      {[-3, 0, 3].map((x) => (
        <mesh key={x} material={m.light} position={[x, 3.18, 0]}>
          <boxGeometry args={[1.2, 0.02, 0.5]} />
        </mesh>
      ))}
    </group>
  );
};

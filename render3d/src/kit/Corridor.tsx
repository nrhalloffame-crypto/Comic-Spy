// School corridor like the approved CS-002 panels: lockers down both walls, tiled floor, cream walls with a
// trim line, ceiling light panels, double doors at the far end. Runs along z (far end at z = -11).
import React, {useMemo} from 'react';
import * as THREE from 'three';
import type {Look} from './look';
import {gradientMap, toonMaterial} from './toon';

function tiles(a: string, b: string): THREE.DataTexture {
  const n = 2;
  const ca = new THREE.Color(a), cb = new THREE.Color(b);
  const data = new Uint8Array(n * n * 4);
  for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) {
    const c = (x + y) % 2 ? ca : cb;
    data.set([c.r * 255, c.g * 255, c.b * 255, 255], (y * n + x) * 4);
  }
  const t = new THREE.DataTexture(data, n, n, THREE.RGBAFormat);
  t.colorSpace = THREE.SRGBColorSpace;
  t.magFilter = THREE.NearestFilter;
  t.minFilter = THREE.NearestFilter;
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.repeat.set(7, 24);
  t.needsUpdate = true;
  return t;
}

const W = 2.3; // half width of the corridor
const NEAR = 4;
const FAR = -11;

export const Corridor: React.FC<{look: Look}> = ({look}) => {
  const s = look.toonSteps;
  const m = useMemo(() => {
    const floor = new THREE.MeshToonMaterial({map: tiles('#d7dde2', '#c3ccd3'), gradientMap: gradientMap(s)});
    return {
      floor,
      wall: toonMaterial('#e8dfc9', s),
      trim: toonMaterial('#8a3333', s),
      lockerA: toonMaterial('#3f6d9e', s),
      lockerB: toonMaterial('#376294', s),
      vent: toonMaterial('#22405f', s),
      handle: toonMaterial('#c9ccd2', s),
      ceiling: toonMaterial('#dcd7ca', s),
      light: new THREE.MeshBasicMaterial({color: '#fffaf0'}),
      door: toonMaterial('#8a6a45', s),
      glass: toonMaterial('#a9c7d6', s),
      brick: toonMaterial('#a8573f', s),
    };
  }, [s]);
  const lockerW = 0.42;
  const zs = Array.from({length: Math.floor((NEAR - FAR - 1) / lockerW)}, (_, i) => NEAR - 0.5 - i * lockerW);
  const length = NEAR - FAR;
  const mid = (NEAR + FAR) / 2;
  return (
    <group>
      <mesh material={m.floor} rotation={[-Math.PI / 2, 0, 0]} position={[0, 0, mid]}>
        <planeGeometry args={[2 * W, length]} />
      </mesh>
      {[-1, 1].map((side) => (
        <group key={side}>
          <mesh material={m.wall} position={[side * (W + 0.05), 1.6, mid]}>
            <boxGeometry args={[0.1, 3.2, length]} />
          </mesh>
          <mesh material={m.trim} position={[side * (W - 0.0), 1.98, mid]}>
            <boxGeometry args={[0.05, 0.09, length]} />
          </mesh>
          {zs.map((z, i) => (
            <group key={i} position={[side * (W - 0.2), 0, z]} rotation={[0, -side * Math.PI / 2, 0]}>
              <mesh material={i % 2 ? m.lockerA : m.lockerB} position={[0, 0.92, 0]}>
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
        </group>
      ))}
      {/* far end: brick wall with double doors */}
      <mesh material={m.brick} position={[0, 1.6, FAR]}>
        <boxGeometry args={[2 * W, 3.2, 0.1]} />
      </mesh>
      {[-0.42, 0.42].map((x) => (
        <group key={x} position={[x, 0, FAR + 0.06]}>
          <mesh material={m.door} position={[0, 1.05, 0]}>
            <boxGeometry args={[0.8, 2.1, 0.04]} />
          </mesh>
          <mesh material={m.glass} position={[0, 1.45, 0.025]}>
            <boxGeometry args={[0.3, 0.6, 0.01]} />
          </mesh>
        </group>
      ))}
      <mesh material={m.ceiling} rotation={[Math.PI / 2, 0, 0]} position={[0, 3.2, mid]}>
        <planeGeometry args={[2 * W, length]} />
      </mesh>
      {Array.from({length: 6}, (_, i) => NEAR - 1 - i * 2.5).map((z) => (
        <mesh key={z} material={m.light} position={[0, 3.18, z]}>
          <boxGeometry args={[1.1, 0.02, 0.5]} />
        </mesh>
      ))}
    </group>
  );
};

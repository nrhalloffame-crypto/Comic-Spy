// Toon (cel) shading: swap every material for MeshToonMaterial with a stepped gradient map.
// NearestFilter keeps the bands hard; with smooth filtering the comic look disappears.
import * as THREE from 'three';

const cache = new Map<number, THREE.DataTexture>();

export function gradientMap(steps: number): THREE.DataTexture {
  const hit = cache.get(steps);
  if (hit) return hit;
  const data = new Uint8Array(steps * 4);
  for (let i = 0; i < steps; i++) {
    const v = Math.round(((i + 1) / steps) * 255);
    data.set([v, v, v, 255], i * 4);
  }
  const tex = new THREE.DataTexture(data, steps, 1, THREE.RGBAFormat);
  tex.minFilter = THREE.NearestFilter;
  tex.magFilter = THREE.NearestFilter;
  tex.generateMipmaps = false;
  tex.needsUpdate = true;
  cache.set(steps, tex);
  return tex;
}

export type ToonOptions = {
  steps: number;
  /** Override colours by material or mesh name (case-insensitive substring), e.g. {shirt: '#3a6ea5'}. */
  colors?: Record<string, string>;
};

function pickColor(name: string, colors?: Record<string, string>): string | undefined {
  if (!colors) return undefined;
  const n = name.toLowerCase();
  for (const [key, value] of Object.entries(colors)) {
    if (n.includes(key.toLowerCase())) return value;
  }
  return undefined;
}

export function toonify(root: THREE.Object3D, opts: ToonOptions): void {
  const gm = gradientMap(opts.steps);
  root.traverse((obj) => {
    const mesh = obj as THREE.Mesh;
    if (!mesh.isMesh) return;
    const convert = (m: THREE.Material): THREE.Material => {
      const old = m as THREE.MeshStandardMaterial;
      const override = pickColor(`${old.name} ${mesh.name}`, opts.colors);
      const toon = new THREE.MeshToonMaterial({
        name: old.name,
        color: override ? new THREE.Color(override) : old.color?.clone() ?? new THREE.Color('#cccccc'),
        map: override ? null : old.map ?? null,
        gradientMap: gm,
        transparent: old.transparent,
        opacity: old.opacity,
        side: old.side,
      });
      return toon;
    };
    mesh.material = Array.isArray(mesh.material) ? mesh.material.map(convert) : convert(mesh.material);
    mesh.castShadow = false;
    mesh.receiveShadow = false;
    mesh.frustumCulled = false; // skinned meshes can be culled wrongly when animated
  });
}

export function toonMaterial(color: string, steps: number, extra: THREE.MeshToonMaterialParameters = {}) {
  return new THREE.MeshToonMaterial({color: new THREE.Color(color), gradientMap: gradientMap(steps), ...extra});
}

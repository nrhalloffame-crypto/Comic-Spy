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

export type Rim = {color: string; strength: number};

/**
 * Fresnel rim light: brightens edges that face away from the camera, the classic noir "edge light"
 * that keeps dark figures readable against a dark street. Pure shader maths, no extra lights.
 */
export function addRim(material: THREE.MeshToonMaterial, rim: Rim): void {
  const color = new THREE.Color(rim.color);
  material.onBeforeCompile = (shader) => {
    shader.uniforms.rimColor = {value: color};
    shader.uniforms.rimStrength = {value: rim.strength};
    shader.fragmentShader = shader.fragmentShader
      .replace('void main() {', 'uniform vec3 rimColor;\nuniform float rimStrength;\nvoid main() {')
      .replace(
        '#include <opaque_fragment>',
        'float rimK = pow(1.0 - clamp(dot(normalize(normal), normalize(vViewPosition)), 0.0, 1.0), 3.0);\n' +
          'outgoingLight += rimColor * step(0.35, rimK) * rimStrength;\n#include <opaque_fragment>',
      );
  };
  material.customProgramCacheKey = () => `rim:${rim.color}:${rim.strength}`;
}

export type ToonOptions = {
  steps: number;
  tint?: number; // multiply colours (night scenes darken characters)
  rim?: Rim | null;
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
      if (opts.tint !== undefined && opts.tint !== 1) toon.color.multiplyScalar(opts.tint);
      if (opts.rim) addRim(toon, opts.rim);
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

// A rigged character that plays animation clips by name on a timeline, e.g.
//   [{at: 0, clip: 'Idle_Loop', loop: true}, {at: 1.0, clip: 'Punch_Cross'}, {at: 2.2, clip: 'Idle_Loop', loop: true}]
// The pose is computed from the frame number alone (mixer.setTime-style), never from wall-clock time,
// so every render of the same frame is identical.
import React, {useLayoutEffect, useMemo} from 'react';
import * as THREE from 'three';
import {clone as cloneSkinned} from 'three/examples/jsm/utils/SkeletonUtils.js';
import {useCurrentFrame, useVideoConfig} from 'remotion';
import type {GLTF} from 'three/examples/jsm/loaders/GLTFLoader.js';
import {ANIMATION_LIBRARIES, asset} from './assets';
import {toonify} from './toon';
import {applyFace, faceMeshes, faceWeights, type FaceTrack} from './face';
import {useGltfs} from './useGltf';

export type CharacterFiles = {model: GLTF; libraries: GLTF[]};

/**
 * Load a character's model and the animation libraries OUTSIDE the 3D canvas, before it mounts.
 * The canvas only redraws on frame changes, so anything that arrives later would miss a still frame.
 */
export function useCharacterFiles(modelPath: string): CharacterFiles | null {
  const files = useGltfs([asset(modelPath), ...ANIMATION_LIBRARIES.map(asset)]);
  return useMemo(() => (files ? {model: files[0], libraries: files.slice(1)} : null), [files]);
}

/** Load several characters (plus the shared animation libraries) in one go, before the canvas mounts. */
export function useCastFiles(modelPaths: string[]): Record<string, CharacterFiles> | null {
  const files = useGltfs([...modelPaths.map(asset), ...ANIMATION_LIBRARIES.map(asset)]);
  return useMemo(() => {
    if (!files) return null;
    const libraries = files.slice(modelPaths.length);
    return Object.fromEntries(modelPaths.map((p, i) => [p, {model: files[i], libraries}]));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [files]);
}

// time: hold the clip at this many seconds into it (a frozen pose, used by blocking stills).
export type ClipCue = {at: number; clip: string; loop?: boolean; speed?: number; time?: number};

export type CharacterProps = {
  files: CharacterFiles; // from useCharacterFiles(), loaded before the canvas mounts
  timeline: ClipCue[];
  position?: [number, number, number];
  rotationY?: number;
  height?: number; // metres; the model is scaled to this standing height
  toonSteps: number;
  colors?: Record<string, string>;
  tint?: number;
  rim?: {color: string; strength: number} | null;
  blend?: number; // seconds of cross-fade between clips
  face?: FaceTrack; // expressions, talking and blinking (cartoon faces from blender/face_kit.py)
};

function clipMap(libs: {animations: THREE.AnimationClip[]}[]): Map<string, THREE.AnimationClip> {
  const m = new Map<string, THREE.AnimationClip>();
  for (const lib of libs) for (const c of lib.animations) if (!m.has(c.name)) m.set(c.name, c);
  return m;
}

function localTime(cue: ClipCue, t: number, clip: THREE.AnimationClip): number {
  if (cue.time !== undefined) return Math.min(Math.max(cue.time, 0), Math.max(clip.duration - 1e-3, 0));
  const raw = (t - cue.at) * (cue.speed ?? 1);
  if (cue.loop) return ((raw % clip.duration) + clip.duration) % clip.duration;
  return Math.min(Math.max(raw, 0), Math.max(clip.duration - 1e-3, 0));
}

export const Character: React.FC<CharacterProps> = (props) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();

  const built = useMemo(() => {
    const {model, libraries: libs} = props.files;
    const root = cloneSkinned(model.scene) as THREE.Object3D;
    toonify(root, {steps: props.toonSteps, colors: props.colors, tint: props.tint, rim: props.rim});
    // Normalise standing height so every body fits the same set.
    const box = new THREE.Box3().setFromObject(root);
    const h = box.max.y - box.min.y;
    const scale = h > 0 ? (props.height ?? 1.75) / h : 1;
    const holder = new THREE.Group();
    root.scale.setScalar(scale);
    root.position.y = -box.min.y * scale;
    holder.add(root);
    const mixer = new THREE.AnimationMixer(root);
    const clips = clipMap(libs);
    for (const cue of props.timeline) {
      if (!clips.has(cue.clip)) throw new Error(`unknown animation clip "${cue.clip}"`);
    }
    return {holder, mixer, clips, faces: faceMeshes(root)};
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [props.files]);

  useLayoutEffect(() => {
    const t = frame / fps;
    const cues = props.timeline;
    let i = 0;
    for (let k = 0; k < cues.length; k++) if (cues[k].at <= t) i = k;
    const blend = props.blend ?? 0.2;
    const cur = cues[i];
    const prev = i > 0 ? cues[i - 1] : null;
    const k = prev ? Math.min(1, (t - cur.at) / blend) : 1;
    built.mixer.stopAllAction();
    const apply = (cue: ClipCue, weight: number) => {
      const clip = built.clips.get(cue.clip)!;
      const action = built.mixer.clipAction(clip);
      action.enabled = true;
      action.setEffectiveWeight(weight);
      action.play();
      action.time = localTime(cue, t, clip);
    };
    apply(cur, k);
    if (prev && k < 1) apply(prev, 1 - k);
    built.mixer.update(0);
    if (built.faces.length) applyFace(built.faces, faceWeights(props.face ?? {}, t));
  }, [built, frame, fps, props.timeline, props.blend, props.face]);

  return (
    <primitive
      object={built.holder}
      position={props.position ?? [0, 0, 0]}
      rotation={[0, props.rotationY ?? 0, 0]}
    />
  );
};

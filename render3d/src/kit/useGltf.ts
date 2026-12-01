// Load glTF/GLB files and hold the frame until they are ready (Remotion delayRender), so no frame is
// ever captured with a missing character.
import {useEffect, useState} from 'react';
import {cancelRender, continueRender, delayRender} from 'remotion';
import {GLTFLoader, type GLTF} from 'three/examples/jsm/loaders/GLTFLoader.js';

import {LoadingManager} from 'three';

// Quaternius' Godot/UE glTF files name some normal maps "X_Normal_png.png" and keep them in ../Textures/.
// Toon shading ignores normal maps, but fixing the path avoids 404 noise in every render log.
const manager = new LoadingManager();
manager.setURLModifier((url) =>
  /_Normal(_png)?\.png$/.test(url)
    ? url.replace(/_png\.png$/, '.png').replace('/Godot%20-%20UE/', '/Textures/')
    : url,
);
const loader = new GLTFLoader(manager);
const pending = new Map<string, Promise<GLTF>>();

export function loadGltf(url: string): Promise<GLTF> {
  let p = pending.get(url);
  if (!p) {
    p = loader.loadAsync(url);
    pending.set(url, p);
  }
  return p;
}

export function useGltfs(urls: string[]): GLTF[] | null {
  const key = urls.join('|');
  const [result, setResult] = useState<GLTF[] | null>(null);
  const [handle] = useState(() => delayRender(`loading 3D files: ${key}`, {timeoutInMilliseconds: 120000}));
  useEffect(() => {
    let alive = true;
    Promise.all(urls.map(loadGltf))
      .then((loaded) => {
        if (!alive) return;
        setResult(loaded);
        continueRender(handle);
      })
      .catch((err) => cancelRender(new Error(`could not load ${key}: ${err?.message || err}`)));
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return result;
}

// Load glTF/GLB files and hold the frame until they are ready (Remotion delayRender), so no frame is
// ever captured with a missing character.
import {useEffect, useState} from 'react';
import {cancelRender, continueRender, delayRender} from 'remotion';
import {GLTFLoader, type GLTF} from 'three/examples/jsm/loaders/GLTFLoader.js';

const loader = new GLTFLoader();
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

// Draw once more after every scene part (poses, camera, rain) has updated for this frame.
// Must be the LAST child of <ThreeCanvas>: React runs sibling layout effects in order, so this one
// runs after the others, and the picture Remotion captures always matches the current frame.
import React, {useLayoutEffect} from 'react';
import {useThree} from '@react-three/fiber';
import {useCurrentFrame, useVideoConfig} from 'remotion';
import {renderGate} from './renderGate';

export const FrameSync: React.FC = () => {
  const advance = useThree((s) => s.advance);
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  useLayoutEffect(() => {
    renderGate.open = true;
    try {
      advance((frame * 1000) / fps);
    } finally {
      renderGate.open = false;
    }
  }, [advance, frame, fps]);
  return null;
};

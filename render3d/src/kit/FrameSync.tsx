// Draw once more after every scene part (poses, camera, rain) has updated for this frame.
// Must be the LAST child of <ThreeCanvas>: React runs sibling layout effects in order, so this one
// runs after the others, and the picture Remotion captures always matches the current frame.
import React, {useLayoutEffect} from 'react';
import {useThree} from '@react-three/fiber';
import {useCurrentFrame, useVideoConfig} from 'remotion';

export const FrameSync: React.FC = () => {
  const advance = useThree((s) => s.advance);
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  useLayoutEffect(() => {
    advance((frame * 1000) / fps);
  }, [advance, frame, fps]);
  return null;
};

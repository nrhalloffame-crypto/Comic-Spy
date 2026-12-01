import React from 'react';
import {Composition} from 'remotion';
import {TestShot, type TestShotProps} from './shots/TestShot';

// Shorts format: 1080×1920 at 30 fps, the same as the 2D render service (app/workers/live_render.py).
export const WIDTH = 1080;
export const HEIGHT = 1920;
export const FPS = 30;

export const RemotionRoot: React.FC = () => (
  <>
    <Composition
      id="TestShot"
      component={TestShot}
      width={WIDTH}
      height={HEIGHT}
      fps={FPS}
      durationInFrames={150}
      defaultProps={{look: 'noir', seconds: 5} satisfies TestShotProps}
      calculateMetadata={({props}) => ({durationInFrames: Math.max(1, Math.round(props.seconds * FPS))})}
    />
  </>
);

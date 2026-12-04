import React from 'react';
import {Composition} from 'remotion';
import {TestShot, type TestShotProps} from './shots/TestShot';
import {Turnaround, type TurnaroundProps} from './shots/Turnaround';
import {FACE_OFF_SECONDS, FaceOff, type FaceOffProps} from './shots/FaceOff';
import {CS002} from './shots/CS002';
import {CS002StopMotion, POSE_DEFAULT, PoseShot} from './shots/PoseShot';
import {Ranking, RANKING_DEFAULT} from './shots/Ranking';
import {Blocking, BLOCKING_DEFAULT} from './shots/Blocking';
import {FaceTest, FACETEST_DEFAULT} from './shots/FaceTest';
import {DURATION as CS002_DURATION} from './episodes/cs002';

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
    <Composition
      id="Turnaround"
      component={Turnaround}
      width={WIDTH}
      height={HEIGHT}
      fps={FPS}
      durationInFrames={30}
      defaultProps={{model: 'assets3d/cast/peter_parker.glb', height: 1.7, angle: 0, look: 'noir'} satisfies TurnaroundProps}
    />
    <Composition
      id="FaceOff"
      component={FaceOff}
      width={WIDTH}
      height={HEIGHT}
      fps={FPS}
      durationInFrames={FACE_OFF_SECONDS * FPS}
      defaultProps={{seconds: FACE_OFF_SECONDS} satisfies FaceOffProps}
    />
    <Composition id="CS002" component={CS002} width={WIDTH} height={HEIGHT} fps={FPS}
      durationInFrames={Math.round(CS002_DURATION * FPS)} />
    <Composition id="PoseShot" component={PoseShot} width={WIDTH} height={HEIGHT} fps={FPS}
      durationInFrames={Math.round(POSE_DEFAULT.manifest.duration * FPS)} defaultProps={POSE_DEFAULT}
      calculateMetadata={({props}) => ({durationInFrames: Math.round(props.manifest.duration * FPS)})} />
    <Composition id="CS002StopMotion" component={CS002StopMotion} width={WIDTH} height={HEIGHT} fps={FPS}
      durationInFrames={Math.round(CS002_DURATION * FPS)} defaultProps={{panels: []}} />
    <Composition id="Blocking" component={Blocking} width={WIDTH} height={HEIGHT} fps={FPS}
      durationInFrames={FPS} defaultProps={BLOCKING_DEFAULT}
      // long enough for every time (a frozen frame past the end would clamp); scripts/blocking.sh renders frames 0..n-1
      calculateMetadata={({props}) => ({durationInFrames: Math.max(props.times.length, Math.ceil(props.stage.duration * FPS) + 2)})} />
    <Composition id="FaceTest" component={FaceTest} width={1080} height={1080} fps={FPS}
      durationInFrames={1} defaultProps={FACETEST_DEFAULT}
      calculateMetadata={({props}) => ({durationInFrames: Math.max(1, props.cells.length)})} />
    <Composition id="Ranking" component={Ranking} width={WIDTH} height={HEIGHT} fps={FPS}
      durationInFrames={Math.round(RANKING_DEFAULT.duration * FPS)} defaultProps={RANKING_DEFAULT}
      calculateMetadata={({props}) => ({durationInFrames: Math.round(props.duration * FPS)})} />
  </>
);

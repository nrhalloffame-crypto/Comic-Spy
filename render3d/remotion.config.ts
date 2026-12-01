// Remotion settings for the render3d container (docs/3D_PIPELINE.md).
// Every remotion CLI command loads this file.
import fs from 'fs';
import {Config} from '@remotion/cli/config';

// No GPU in Docker on a Mac: WebGL runs on SwiftShader through ANGLE (software, deterministic).
Config.setChromiumOpenGlRenderer('swangle');
Config.setVideoImageFormat('jpeg');
Config.setJpegQuality(92);
Config.setStillImageFormat('png');
Config.setConcurrency(Number(process.env.RENDER3D_CONCURRENCY || 2));
Config.setOverwriteOutput(true);
// Debian's chromium is the fallback when Remotion's own headless shell can't be installed (Dockerfile).
if (fs.existsSync('/usr/bin/chromium')) {
  Config.setBrowserExecutable('/usr/bin/chromium');
}

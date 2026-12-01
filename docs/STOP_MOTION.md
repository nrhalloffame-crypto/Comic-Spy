# Stop-motion action beats

An action beat (a swing, a fall, a cheer) is drawn as a handful of key poses, each a full picture in the house
style, and played with holds, an impact flash, camera shake and a slow push-in. The approved panel stays the
anchor, so the poses look like the approved art; 3D is not used for the final look.

1. Write the poses: `assets/poses/<CODE>_<PANEL>.yaml` (times in seconds from the panel's start; mark the hit
   with `impact: true`, heavy landings with `shake:`).
2. Draw them: `scripts/poses.sh assets/poses/CS-002_P2.yaml` (render service; Gemini draws pose N from the
   approved panel, pose N-1 and the official cast pictures). Frames already drawn are kept;
   `--redo N` redraws frame N and every frame after it (they depend on it).
3. Render: the `PoseShot` composition in render3d plays `build/poses/<CODE>/<PANEL>_<sequence>/manifest.json`.

Cost: about $0.07 per pose, recorded in `pose_frames` (migration 0027) and counted toward
`IMAGE_SPEND_LIMIT_USD` with panel drawings and depth maps. At most 16 poses per sequence.

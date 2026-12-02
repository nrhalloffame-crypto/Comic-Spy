# Stop-motion action beats

An action beat (a swing, a fall, a cheer) is drawn as a handful of key poses, each a full picture in the house
style, and played with holds, an impact flash, camera shake and a slow push-in. The approved panel stays the
anchor, so the poses look like the approved art; 3D is not used for the final look.

1. Write the key poses: `assets/poses/<CODE>_<PANEL>.yaml` (times in seconds from the panel's start; mark the
   hit with `impact: true`, heavy landings with `shake:`). `tweens: 2` adds two in-between poses per gap, each
   drawn from the keys on both sides, for about 3 frames per key pose (smoother, more natural motion).
2. Draw them: `scripts/poses.sh assets/poses/CS-002_P2.yaml` (render service; Gemini draws pose N from the
   approved panel, pose N-1 and the official cast pictures). Frames already drawn are kept;
   `--redo k3` redraws key 3 and everything that depends on it; `--redo t2_1` redraws one in-between.
3. Render: the `PoseShot` composition in render3d plays `build/poses/<CODE>/<PANEL>_<sequence>/manifest.json`.

Cost: about $0.07 per pose, recorded in `pose_frames` (migration 0027) and counted toward
`IMAGE_SPEND_LIMIT_USD` with panel drawings and depth maps. At most 32 frames per sequence.

## Automatic consistency check

After drawing, `scripts/poses.sh` runs `poses check` (app/control/consistency.py). Each frame is compared with its
neighbours on the part the viewer sees (`view: square` for P2's screen layout):

- **background drift:** where the neighbours agree (hallway, crowd), this frame must agree too;
- **novelty:** small areas with nothing like them nearby in the neighbouring frames (stray text, a changed face
  or shirt).

Frames well above the sequence's typical level are redrawn on their own (`k3!`), up to two tries; the rest are
listed in `check.json` for review. The first key is never redrawn automatically. A mistake shared by neighbouring
frames passes the check (they agree with each other), so the contact-sheet review stays.

## Comic effects

`render3d/src/kit/ComicFX.tsx` draws a comic-book layer over the poses when the render runs with `comic: true`:
sound-effect bursts (jagged star, Bangers lettering, pop-in), action lines, an impact frame (black with white
lines for 3 frames), focus lines for crowd moments, and a printed-paper finish (paper tone and a faint Ben-Day
dot screen). The camera push-in and shake step at 12 fps so motion feels hand-animated. Ideas after the
bright-kit comic look (`_comic.js`, `_anime.js`), used with its developer's permission and rebuilt in SVG.

Effects are written per panel in the pose file and travel through the manifest:

```yaml
fx:
  - {kind: burst, at: 4.65, dur: 0.95, x: 700, y: 330, r: 190, text: "POW!"}   # x, y in the panel's frame
  - {kind: impact, at: 4.55, cx: 560, cy: 500}
  - {kind: lines, at: 4.65, dur: 0.5, cx: 560, cy: 500, r0: 340}
  - {kind: focus, at: 6.42, dur: 2.5}
```

Put an impact before the burst that follows it, keep bursts off faces and out of the caption band.

## Loop endings (PK-08, once approved)

The last key pose of P5 mirrors P1's opening pose (same set, same character positions) and the last line runs back
into the first, so the replay is seamless. No fade at the end of the picture or the sound.

## QC before posting

`scripts/qc.sh VIDEO --episode CS-00X [--fix-loudness]` (app/control/qc.py) checks the finished Short: 1080 × 1920
at 30 fps with every frame and sound to the end, loudness near -14 LUFS (true peak under -1 dBTP; `--fix-loudness`
writes a normalised copy), brightness, a caption-band strip to look at (`<name>_captions.png`), and Gemini
re-hearing the narration over the music and effects (92 % of the script's words or better). Bursts in pose files
are refused when they would touch the captions.

## Posting

Space uploads out: about two a day at most (ten in one day buried the later ones on another channel). After a
manual upload, add its title to `data/packaging/posted.yaml` so the title-shape rotation (PK-09) counts it.

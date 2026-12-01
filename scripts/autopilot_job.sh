#!/usr/bin/env bash
# Current autopilot step (run by scripts/autopilot.sh on the Mac). Changes with each step; history is in git.
# Step: CS-002 P2 as stop-motion, tripled: 9 key poses + 2 in-betweens per gap = 25 frames + side-by-side with the animatic and 3D
# → build/render3d/cs002/p2_stopmotion.mp4, p2_compare.mp4, p2_poses.png
set -euo pipefail
cd "$(dirname "$0")/.."
R=(docker compose -f infra/compose.yaml --profile render3d)
OUT=build/render3d/cs002
EP=assets3d/episodes/CS-002
POSES=build/poses/CS-002/P2_fight
mkdir -p "$OUT" "$EP" build/poses && chmod a+rwX "$OUT" build/poses

# 1. Draw the poses (render service, Gemini on Vertex; frames already drawn are kept). The first test's 8 poses
#    (00–07.png) become key poses k0–k7.
for i in 0 1 2 3 4 5 6 7; do
  if [[ -f "$POSES/0$i.png" && ! -f "$POSES/k$i.png" ]]; then mv "$POSES/0$i.png" "$POSES/k$i.png"; fi
done
rm -f "$EP/poses/P2_fight/"*.png "$OUT/poses/"*.png 2>/dev/null || true
code=0; scripts/poses.sh assets/poses/CS-002_P2.yaml || code=$?
mkdir -p "$OUT/poses" && cp "$POSES"/*.png "$OUT/poses/" 2>/dev/null || true   # for review, even if a pose failed
ls -la "$POSES"
[[ $code -eq 0 ]] || { echo "pose drawing failed (exit $code)"; exit "$code"; }

# 2. Stage them for the renderer, with P2's slice of the approved narration.
mkdir -p "$EP/poses/P2_fight"
cp "$POSES"/*.png "$POSES/manifest.json" "$EP/poses/P2_fight/"
F=(docker run --rm -v "$PWD:/w" -w /w --entrypoint ffmpeg comic-spy-render:local -v error -y)
"${F[@]}" -i "$OUT/narration.wav" -ss 8.667 -to 15.933 "$EP/narration_P2.wav"

# 3. Render the stop-motion P2.
props=$(python3 -c 'import json,sys; print(json.dumps({"dir":"assets3d/episodes/CS-002/poses/P2_fight","manifest":json.load(open(sys.argv[1]))}))' "$POSES/manifest.json")
start=$(date +%s)
"${R[@]}" run --rm -T render3d render src/index.ts PoseShot out/cs002/p2_stopmotion.mp4 --props="$props" --log=error
echo "render: $(( $(date +%s) - start ))s"

# 4. Review material: the poses side by side, and approved animatic | 3D | stop-motion for the same 7.3 s.
python3 -c 'import json,sys; [print("file \x27%s\x27" % f["file"]) for f in json.load(open(sys.argv[1]))["frames"]]' \
  "$POSES/manifest.json" > "$POSES/order.txt"
"${F[@]}" -f concat -safe 0 -i "$POSES/order.txt" -vf "scale=216:-1,crop=216:216:0:(ih-216)/2,tile=5x5" -frames:v 1 "$OUT/p2_poses.png"
"${F[@]}" -ss 8.667 -t 7.266 -i "$OUT/animatic.mp4" -ss 8.667 -t 7.266 -i "$OUT/cs002_3d.mp4" -i "$OUT/p2_stopmotion.mp4" \
  -filter_complex "[0:v]scale=540:960,setsar=1,drawtext=text='approved animatic':x=12:y=12:fontsize=28:fontcolor=white:box=1:boxcolor=black@0.6[a];\
[1:v]scale=540:960,setsar=1,drawtext=text='3D':x=12:y=12:fontsize=28:fontcolor=white:box=1:boxcolor=black@0.6[b];\
[2:v]scale=540:960,setsar=1,drawtext=text='stop-motion':x=12:y=12:fontsize=28:fontcolor=white:box=1:boxcolor=black@0.6[c];\
[a][b][c]hstack=inputs=3[v]" -map "[v]" -map 2:a -c:v libx264 -crf 22 -preset veryfast -c:a aac -shortest "$OUT/p2_compare.mp4"
ls -la "$OUT" | grep p2_

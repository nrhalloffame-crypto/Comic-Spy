#!/usr/bin/env bash
# Current autopilot step (run by scripts/autopilot.sh on the Mac). Changes with each step; history is in git.
# Step: CS-002 face-off 3D preview → build/render3d/faceoff/ (video + contact sheet).
set -euo pipefail
cd "$(dirname "$0")/.."
R=(docker compose -f infra/compose.yaml --profile render3d)
OUT=build/render3d/faceoff
mkdir -p "$OUT" && chmod a+rwX "$OUT"

start=$(date +%s)
"${R[@]}" run --rm -T render3d render src/index.ts FaceOff out/faceoff/faceoff.mp4 --log=error
echo "render: $(( $(date +%s) - start ))s"

# Contact sheet: 12 frames across the 8 seconds, labelled with their frame numbers.
docker run --rm -v "$PWD/$OUT:/w" --entrypoint ffmpeg comic-spy-render:local -v error -y -i /w/faceoff.mp4 \
  -vf "select='not(mod(n\,20))',scale=270:-1,drawtext=text='%{n}':x=8:y=8:fontsize=22:fontcolor=white:box=1:boxcolor=black@0.6,tile=6x2" \
  -frames:v 1 /w/contact.png 2>/dev/null \
|| docker run --rm -v "$PWD/$OUT:/w" --entrypoint ffmpeg comic-spy-render:local -v error -y -i /w/faceoff.mp4 \
  -vf "select='not(mod(n\,20))',scale=270:-1,tile=6x2" -frames:v 1 /w/contact.png
ls -la "$OUT"

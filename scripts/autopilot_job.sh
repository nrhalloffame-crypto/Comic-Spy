#!/usr/bin/env bash
# Current autopilot step (run by scripts/autopilot.sh on the Mac). Changes with each step; history is in git.
# Step: rebuild the 3D cast (smoother shoes), then the CS-002 face-off preview → build/render3d/faceoff/.
set -euo pipefail
cd "$(dirname "$0")/.."
R=(docker compose -f infra/compose.yaml --profile render3d)
OUT=build/render3d/faceoff
mkdir -p "$OUT" && chmod a+rwX "$OUT"

scripts/cast3d.sh make
start=$(date +%s)
"${R[@]}" run --rm -T render3d render src/index.ts FaceOff out/faceoff/faceoff.mp4 --log=error
echo "render: $(( $(date +%s) - start ))s"
docker run --rm -v "$PWD/$OUT:/w" --entrypoint ffmpeg comic-spy-render:local -v error -y -i /w/faceoff.mp4 \
  -vf "select='not(mod(n\,20))',scale=270:-1,drawtext=text='%{n}':x=8:y=8:fontsize=22:fontcolor=white:box=1:boxcolor=black@0.6,tile=6x2" \
  -frames:v 1 /w/contact.png
for s in peter_parker flash_thompson; do scripts/cast3d.sh turnaround "$s" >/dev/null; done
ls -la "$OUT"

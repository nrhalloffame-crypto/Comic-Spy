#!/usr/bin/env bash
# Current autopilot step (run by scripts/autopilot.sh on the Mac). Changes with each step; history is in git.
# Step: RK-001 review material while three entries wait for the owner's restaging choice: contact sheets of the drawn
# entries (E1, E3, E5) and Kristen's voice lines (fixed recording) → build/render3d/rk001/
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
OUT=build/render3d/rk001
mkdir -p "$OUT" && chmod a+rwX "$OUT"
C=(docker compose -f infra/compose.yaml --profile tools)
F=(docker run --rm -v "$PWD:/w" -w /w --entrypoint ffmpeg comic-spy-render:local -v error -y)
"${C[@]}" build render
for d in E1_boxing E3_framed E5_bestman; do
  src="build/poses/RK-001/$d"
  python3 -c 'import json,sys; [print("file \x27%s\x27" % f["file"]) for f in json.load(open(sys.argv[1]))["frames"]]' \
    "$src/manifest.json" > "$src/order.txt"
  "${F[@]}" -f concat -safe 0 -i "$src/order.txt" -vf "scale=300:-1,tile=7x1" -frames:v 1 "$OUT/sheet_$d.png"
  cp "$src/check.json" "$OUT/check_$d.json"
done
"${C[@]}" run --rm -T -v "$PWD/assets/ranking:/app/assets/ranking:ro" render ranking voice /app/assets/ranking/RK-001.yaml
mkdir -p "$OUT/voice" && cp build/ranking/RK-001/voice/intro.wav build/ranking/RK-001/voice/E?.wav "$OUT/voice/"
ls -la "$OUT" "$OUT/voice"

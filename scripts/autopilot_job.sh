#!/usr/bin/env bash
# Current autopilot step (run by scripts/autopilot.sh on the Mac). Changes with each step; history is in git.
# Step: RK-001 — redraw frames 2-7 of the three drawn entries (E1, E3, E5) now that a new scene anchors on its own
# first frame, then contact sheets for review → build/render3d/rk001/
set -euo pipefail
cd "$(dirname "$0")/.."
OUT=build/render3d/rk001
mkdir -p "$OUT" && chmod a+rwX "$OUT"
F=(docker run --rm -v "$PWD:/w" -w /w --entrypoint ffmpeg comic-spy-render:local -v error -y)
for e in E1 E3 E5; do
  echo "== poses $e"
  scripts/poses.sh "assets/poses/RK-001/$e.yaml" --redo k1 || true
done
for d in E1_boxing E3_framed E5_bestman; do
  src="build/poses/RK-001/$d"
  python3 -c 'import json,sys; [print("file \x27%s\x27" % f["file"]) for f in json.load(open(sys.argv[1]))["frames"]]' \
    "$src/manifest.json" > "$src/order.txt"
  "${F[@]}" -f concat -safe 0 -i "$src/order.txt" -vf "scale=300:-1,tile=7x1" -frames:v 1 "$OUT/sheet_$d.png"
  cp "$src/check.json" "$OUT/check_$d.json"
done
ls -la "$OUT"

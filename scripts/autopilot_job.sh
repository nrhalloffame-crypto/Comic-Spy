#!/usr/bin/env bash
# Current autopilot step (run by scripts/autopilot.sh on the Mac). Changes with each step; history is in git.
# Step: all of CS-002 as stop-motion (P1, P4, P5 at triple density with Kristen's new look; P3 light; P2 fixes)
# → build/render3d/cs002/cs002_stopmotion.mp4, cs002_stopmotion_contact.png, poses_P1..P5.png
set -euo pipefail
cd "$(dirname "$0")/.."
R=(docker compose -f infra/compose.yaml --profile render3d)
OUT=build/render3d/cs002
EP=assets3d/episodes/CS-002
mkdir -p "$OUT" "$EP" build/poses && chmod a+rwX "$OUT" build/poses
F=(docker run --rm -v "$PWD:/w" -w /w --entrypoint ffmpeg comic-spy-render:local -v error -y)
seq_of() { case $1 in P1) echo hook;; P2) echo fight;; P3) echo portrait2;; P4) echo crowd2;; P5) echo payoff2;; esac; }

# 1. Draw every panel's poses (frames already drawn are kept). A refused or failed panel doesn't stop the others.
failed=()
for p in P2 P1 P3 P4 P5; do
  extra=()
  if [[ $p == P2 && ! -f build/poses/CS-002/P2_fight/.fix1 ]]; then
    extra=(--redo k8 --redo 'k5!')   # Flash's red face (k8 and the two frames before it); the "scuff" lettering
  fi
  if [[ $p == P4 && -f build/poses/CS-002/P2_fight/k8.png ]]; then   # P4/P5 start from P2's last frame
    "${F[@]}" -i build/poses/CS-002/P2_fight/k8.png -vf "crop=iw:iw:0:(ih-iw)/2" build/poses/CS-002/P2_fight/k8_square.png
  fi
  echo "== poses $p"
  if scripts/poses.sh "assets/poses/CS-002_$p.yaml" ${extra[@]+"${extra[@]}"}; then
    if [[ $p == P2 ]]; then touch build/poses/CS-002/P2_fight/.fix1; fi
  else
    failed+=("$p")
  fi
done

# 2. Stage the frames for the renderer and build the props for the whole Short.
panels=()
for p in P1 P2 P3 P4 P5; do
  src="build/poses/CS-002/${p}_$(seq_of $p)"
  dst="$EP/poses/${p}_$(seq_of $p)"
  [[ -f "$src/manifest.json" ]] || continue
  mkdir -p "$dst" && rm -f "$dst"/*.png && cp "$src"/*.png "$src/manifest.json" "$dst/"
  python3 -c 'import json,sys; [print("file \x27%s\x27" % f["file"]) for f in json.load(open(sys.argv[1]))["frames"]]' \
    "$src/manifest.json" > "$src/order.txt"
  "${F[@]}" -f concat -safe 0 -i "$src/order.txt" -vf "scale=216:-1,tile=5x5" -frames:v 1 "$OUT/poses_$p.png" || true
  if [[ -f "$src/check.json" ]]; then cp "$src/check.json" "$OUT/check_$p.json"; fi
  panels+=("$dst")
done
props=$(python3 - "${panels[@]}" <<'PY'
import json, sys
print(json.dumps({"panels": [{"dir": d, "manifest": json.load(open(d + "/manifest.json"))} for d in sys.argv[1:]]}))
PY
)

# 3. Render the whole Short with the approved narration and sound effects.
start=$(date +%s)
"${R[@]}" run --rm -T render3d render src/index.ts CS002StopMotion out/cs002/cs002_stopmotion.mp4 \
  --props="$props" --log=error
echo "render: $(( $(date +%s) - start ))s"
"${F[@]}" -i "$OUT/cs002_stopmotion.mp4" \
  -vf "select='not(mod(n\,45))',scale=216:-1,drawtext=text='%{n}':x=6:y=6:fontsize=20:fontcolor=white:box=1:boxcolor=black@0.6,tile=10x3" \
  -frames:v 1 "$OUT/cs002_stopmotion_contact.png"
ls -la "$OUT" | grep -E "stopmotion|poses_"
if (( ${#failed[@]} )); then echo "pose drawing failed for: ${failed[*]}"; exit 1; fi

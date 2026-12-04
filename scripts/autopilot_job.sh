#!/usr/bin/env bash
# Current autopilot step (run by scripts/autopilot.sh on the Mac). Changes with each step; history is in git.
# Step: CS-002 practice with 3D blocking (owner, 2026-12-03), part 2: blocking stills (reviewed), then Gemini draws
# P2, P1, P4, P5 from them in the approved comic style (P3, a single close-up, reuses portrait2), then the whole Short
# renders with the comic effects layer, plus a side-by-side with the earlier stop-motion version.
# Round 4: P1 only — its 3D set-up now matches the approved P1 panel (Peter left, Flash right; the original
# storyboard switches sides at the cut into the fight), so the opening frame and the rest agree.
# Round 3: blocking stills without the hallway (figures on a plain floor) so no set colours reach the drawings
# (round 1 took the 3D set's grey tiles and red/yellow end wall in P1, P4, P5); P1, P4, P5 redrawn in full.
# Round 2 (superseded): P1's first five frames had Peter and Flash swapped → redraw them; P5 took the 3D set's colours, drew
# Kristen small and full-length → redrawn whole with a firmer layout note. P2, P3, P4 kept.
# → build/render3d/cs002_3d/cs002_3d_practice.mp4, cs002_compare.mp4, poses_P*.png
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
for i in $(seq 1 540); do docker info >/dev/null 2>&1 && break; [[ $i == 1 ]] && echo "waiting for Docker…"; sleep 20; done
docker builder prune -af >/dev/null || true
docker image prune -f >/dev/null || true
C=(docker compose -f infra/compose.yaml --profile tools)
R=(docker compose -f infra/compose.yaml --profile render3d)
F=(docker run --rm -v "$PWD:/w" -w /w --entrypoint ffmpeg comic-spy-render:local -v error -y)
"${C[@]}" build
"${R[@]}" build render3d
"${C[@]}" run --rm -T migrate
OUT=build/render3d/cs002_3d
EP=assets3d/episodes/CS-002
mkdir -p "$OUT" build/render3d/blocking build/poses && chmod a+rwX "$OUT" build/render3d/blocking build/poses
seq_of() { case $1 in P1) echo hook3d;; P2) echo fight3d;; P3) echo portrait2;; P4) echo crowd3d;; P5) echo payoff3d;; esac; }

# 1. Blocking stills (CPU only).
for p in P1; do
  scripts/blocking.sh "assets/poses/CS-002_${p}_3d.yaml" "assets/poses/stage/CS-002_$p.json"
  cp "build/render3d/blocking/CS-002/$p/contact.png" "$OUT/blocking_$p.png"
done

# 2. Drawings (about $0.07 each). P2 first: P4 and P5 start from its last frame.
failed=()
for p in P1; do
  echo "== poses $p"
  redo=()
  redo=(--redo k0)
  if [[ $p == P4 || $p == P5 ]]; then
    k8=build/poses/CS-002/P2_fight3d/k8.png
    [[ -f $k8 ]] && "${F[@]}" -i "$k8" -vf "crop=iw:iw:0:(ih-iw)/2" build/poses/CS-002/P2_fight3d/k8_square.png
  fi
  scripts/poses.sh "assets/poses/CS-002_${p}_3d.yaml" "${redo[@]}" || failed+=("$p")
done

# 3. Stage frames, sheets and props; render the Short in the comic look.
panels=()
for p in P1 P2 P3 P4 P5; do
  src="build/poses/CS-002/${p}_$(seq_of $p)"
  dst="$EP/poses3d/${p}_$(seq_of $p)"
  [[ -f "$src/manifest.json" ]] || { echo "no frames for $p"; continue; }
  mkdir -p "$dst" && rm -f "$dst"/*.png && cp "$src"/*.png "$src/manifest.json" "$dst/"
  python3 -c 'import json,sys; [print("file \x27%s\x27" % f["file"]) for f in json.load(open(sys.argv[1]))["frames"]]' \
    "$src/manifest.json" > "$src/order.txt"
  "${F[@]}" -f concat -safe 0 -i "$src/order.txt" -vf "scale=216:-1,tile=5x5" -frames:v 1 "$OUT/poses_$p.png" || true
  panels+=("$dst")
done
python3 - "${panels[@]}" > "$OUT/props.json" <<'PY'
import json, sys
print(json.dumps({"comic": True,
                  "panels": [{"dir": d, "manifest": json.load(open(d + "/manifest.json"))} for d in sys.argv[1:]]}))
PY
start=$(date +%s)
"${R[@]}" run --rm -T render3d render src/index.ts CS002StopMotion out/cs002_3d/cs002_3d_practice.mp4 \
  --props=out/cs002_3d/props.json --log=error
echo "render: $(( $(date +%s) - start ))s"
"${F[@]}" -i "$OUT/cs002_3d_practice.mp4" \
  -vf "select='not(mod(n\,45))',scale=216:-1,drawtext=text='%{n}':x=6:y=6:fontsize=20:fontcolor=white:box=1:boxcolor=black@0.6,tile=10x3" \
  -frames:v 1 "$OUT/cs002_3d_contact.png"
# Side by side: the earlier stop-motion (left) and the 3D-blocked practice (right).
if [[ -f build/render3d/cs002/cs002_stopmotion.mp4 ]]; then
  "${F[@]}" -i build/render3d/cs002/cs002_stopmotion.mp4 -i "$OUT/cs002_3d_practice.mp4" -filter_complex \
    "[0:v]scale=540:960,drawtext=text='BEFORE':x=20:y=20:fontsize=36:fontcolor=white:box=1:boxcolor=black@0.6[a];\
[1:v]scale=540:960,drawtext=text='3D BLOCKING':x=20:y=20:fontsize=36:fontcolor=white:box=1:boxcolor=black@0.6[b];\
[a][b]hstack=inputs=2[v]" -map "[v]" -map 1:a -c:v libx264 -crf 23 -preset veryfast -c:a aac -shortest "$OUT/cs002_compare.mp4"
fi
ls -la "$OUT"
if (( ${#failed[@]} )); then echo "pose drawing failed for: ${failed[*]}"; exit 1; fi

#!/usr/bin/env bash
# Current autopilot step (run by scripts/autopilot.sh on the Mac). Changes with each step; history is in git.
# Step: CS-004 "Ranking J. Jonah Jameson's Wildest Comic Book Moments", start to finish: Jameson's reference sheet
# (E6), the five entries (E1-E5), Kristen's lines at 1.25x, render, contact sheet and QC → build/render3d/cs004/
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
OUT=build/render3d/cs004
EP=assets3d/episodes/CS-004
mkdir -p "$OUT" "$EP/voice" build/poses build/ranking && chmod a+rwX "$OUT" build/poses build/ranking
C=(docker compose -f infra/compose.yaml --profile tools)
F=(docker run --rm -v "$PWD:/w" -w /w --entrypoint ffmpeg comic-spy-render:local -v error -y)
seq_of() { case $1 in E1) echo robots;; E2) echo faints;; E3) echo mayor;; E4) echo auntmay;; E5) echo ally;; esac; }

# 1. Poses: Jameson's reference first (every entry attaches it), then the five entries. A failed entry is retried once.
scripts/poses.sh assets/poses/CS-004/E6.yaml
cp build/poses/CS-004/E6_jameson/k0.png "$OUT/jameson_ref.png"
failed=()
for e in E1 E2 E3 E4 E5; do
  echo "== poses $e"
  scripts/poses.sh "assets/poses/CS-004/$e.yaml" || scripts/poses.sh "assets/poses/CS-004/$e.yaml" || failed+=("$e")
done
if (( ${#failed[@]} )); then echo "pose drawing failed for: ${failed[*]}"; exit 1; fi

# 2. Kristen's lines (1.25x) and the timing plan.
"${C[@]}" run --rm -T -v "$PWD/assets/ranking:/app/assets/ranking:ro" render ranking voice /app/assets/ranking/CS-004.yaml
rm -f "$EP/voice/"*.wav
cp build/ranking/CS-004/voice/intro.wav build/ranking/CS-004/voice/E?.wav "$EP/voice/"

# 3. Sound effects: a comic pop, plus the whoosh and impact made for CS-002.
cp assets3d/episodes/CS-002/sfx_whoosh.wav assets3d/episodes/CS-002/sfx_impact.wav "$EP/"
"${F[@]}" -f lavfi -i "aevalsrc='0.8*sin(2*PI*(900-700*t/0.12)*t)*exp(-t*28)':d=0.16:s=48000" -ac 1 "$EP/sfx_pop.wav"

# 4. Stage each entry's frames, review sheets, and the render props.
rm -rf "$EP/poses"
for e in E1 E2 E3 E4 E5; do
  src="build/poses/CS-004/${e}_$(seq_of $e)"; dst="$EP/poses/$e"
  mkdir -p "$dst" && cp "$src"/*.png "$src/manifest.json" "$dst/"
  python3 -c 'import json,sys; [print("file \x27%s\x27" % f["file"]) for f in json.load(open(sys.argv[1]))["frames"]]' \
    "$src/manifest.json" > "$src/order.txt"
  "${F[@]}" -f concat -safe 0 -i "$src/order.txt" -vf "scale=300:-1,tile=7x1" -frames:v 1 "$OUT/sheet_${e}_$(seq_of $e).png"
  cp "$src/check.json" "$OUT/check_${e}.json" 2>/dev/null || true
done
props=$(python3 - <<'PY'
import json
p = json.load(open("build/ranking/CS-004/plan.json"))
for e in p["entries"]:
    d = f"assets3d/episodes/CS-004/poses/{e['id']}"
    e["dir"] = d
    e["manifest"] = json.load(open(d + "/manifest.json"))
p["dir"] = "assets3d/episodes/CS-004"
print(json.dumps(p))
PY
)
python3 - > "$OUT/script.txt" <<'PY'
import json
p = json.load(open("build/ranking/CS-004/plan.json"))
print(p["intro"]); [print(e["line"]) for e in p["entries"]]
PY

# 5. Render, contact sheet, QC.
start=$(date +%s)
docker compose -f infra/compose.yaml --profile render3d run --rm -T render3d render src/index.ts Ranking \
  out/cs004/cs004.mp4 --props="$props" --log=error
echo "render: $(( $(date +%s) - start ))s"
"${F[@]}" -i "$OUT/cs004.mp4" -vf "select='not(mod(n\,30))',scale=216:-1,tile=8x3" -frames:v 1 "$OUT/cs004_contact.png"
scripts/qc.sh "$OUT/cs004.mp4" --script "$OUT/script.txt" --fix-loudness || true
ls -la "$OUT"

#!/usr/bin/env bash
# Current autopilot step (run by scripts/autopilot.sh on the Mac). Changes with each step; history is in git.
# Step: Ranking Short pilot RK-001 "Ranking Flash Thompson's Wildest Moments" (owner, 2026-12-02): 6 stop-motion
# entries (42 drawings), Kristen's lines, comic leaderboard, render and QC → build/render3d/rk001/
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
OUT=build/render3d/rk001
EP=assets3d/episodes/RK-001
mkdir -p "$OUT" "$EP/voice" build/poses build/ranking && chmod a+rwX "$OUT" build/poses build/ranking
C=(docker compose -f infra/compose.yaml --profile tools)
F=(docker run --rm -v "$PWD:/w" -w /w --entrypoint ffmpeg comic-spy-render:local -v error -y)

# 1. Draw and check each entry's poses (frames already drawn are kept; a failed entry doesn't stop the others).
failed=()
for e in E1 E2 E3 E4 E5 E6; do
  echo "== poses $e"
  scripts/poses.sh "assets/poses/RK-001/$e.yaml" || failed+=("$e")
done

# 2. Kristen's lines and the timing plan.
"${C[@]}" run --rm -T -v "$PWD/assets/ranking:/app/assets/ranking:ro" render ranking voice /app/assets/ranking/RK-001.yaml
cp build/ranking/RK-001/voice/intro.wav build/ranking/RK-001/voice/E?.wav "$EP/voice/"

# 3. Sound effects: a comic pop, plus the whoosh and impact made for CS-002.
cp assets3d/episodes/CS-002/sfx_whoosh.wav assets3d/episodes/CS-002/sfx_impact.wav "$EP/"
"${F[@]}" -f lavfi -i "aevalsrc='0.8*sin(2*PI*(900-700*t/0.12)*t)*exp(-t*28)':d=0.16:s=48000" -ac 1 "$EP/sfx_pop.wav"

# 4. Stage each entry's frames and build the render props.
seq_of() { case $1 in E1) echo boxing;; E2) echo fanclub;; E3) echo framed;; E4) echo fakespidey;; E5) echo bestman;; E6) echo venom;; esac; }
for e in E1 E2 E3 E4 E5 E6; do
  src="build/poses/RK-001/${e}_$(seq_of $e)"; dst="$EP/poses/$e"
  mkdir -p "$dst" && rm -f "$dst"/*.png && cp "$src"/*.png "$src/manifest.json" "$dst/" || true
done
props=$(python3 - <<'PY'
import json
p = json.load(open("build/ranking/RK-001/plan.json"))
for e in p["entries"]:
    d = f"assets3d/episodes/RK-001/poses/{e['id']}"
    e["dir"] = d
    e["manifest"] = json.load(open(d + "/manifest.json"))
p["dir"] = "assets3d/episodes/RK-001"
print(json.dumps(p))
PY
)
python3 -c 'import json,sys; [print(e["line"]) for e in json.load(open("build/ranking/RK-001/plan.json"))["entries"]]' \
  | cat <(python3 -c 'import json; print(json.load(open("build/ranking/RK-001/plan.json"))["intro"])') - > "$OUT/script.txt"

# 5. Render, contact sheet, QC.
start=$(date +%s)
docker compose -f infra/compose.yaml --profile render3d run --rm -T render3d render src/index.ts Ranking \
  out/rk001/rk001.mp4 --props="$props" --log=error
echo "render: $(( $(date +%s) - start ))s"
"${F[@]}" -i "$OUT/rk001.mp4" -vf "select='not(mod(n\,30))',scale=216:-1,tile=9x3" -frames:v 1 "$OUT/rk001_contact.png"
for e in E1 E2 E3 E4 E5 E6; do
  src="build/poses/RK-001/${e}_$(seq_of $e)"; cp "$src/check.json" "$OUT/check_$e.json" 2>/dev/null || true
done
scripts/qc.sh "$OUT/rk001.mp4" --script "$OUT/script.txt" --fix-loudness || true
ls -la "$OUT"
if (( ${#failed[@]} )); then echo "pose drawing failed for: ${failed[*]}"; exit 1; fi

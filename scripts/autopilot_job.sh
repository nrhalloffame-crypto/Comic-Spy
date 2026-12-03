#!/usr/bin/env bash
# Current autopilot step (run by scripts/autopilot.sh on the Mac). Changes with each step; history is in git.
# Step: put the on-screen source tags (owner, 2026-12-03: every fact shows its comic/movie and year) on the videos
# already made: CS-004 (Jameson) and CS-003 (Flash, spec RK-001). No drawing and no new speech (stored clips, 1.25x).
# Output: build/render3d/cs004/cs004_sources.mp4 and build/render3d/rk001/rk001_sources.mp4 (+ contact sheets, QC).
# Also: CS-005 research, Gemini watches the five candidate rescue clips. Docker's disk filled up twice (build cache): the cache is cleared first.
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
docker builder prune -af >/dev/null || true
docker image prune -f >/dev/null || true
C=(docker compose -f infra/compose.yaml --profile tools)
F=(docker run --rm -v "$PWD:/w" -w /w --entrypoint ffmpeg comic-spy-render:local -v error -y)
"${C[@]}" build
"${C[@]}" run --rm -T migrate
mkdir -p build/poses build/ranking && chmod a+rwX build/poses build/ranking

render_one() {  # CODE OUTNAME "E1:seq E2:seq ..."
  local code=$1 name=$2 seqs=$3
  local OUT=build/render3d/$name EP=assets3d/episodes/$code
  mkdir -p "$OUT" "$EP/voice" && chmod a+rwX "$OUT"
  "${C[@]}" run --rm -T -v "$PWD/assets/ranking:/app/assets/ranking:ro" render ranking voice "/app/assets/ranking/$code.yaml"
  rm -f "$EP/voice/"*.wav
  cp "build/ranking/$code/voice/intro.wav" build/ranking/$code/voice/E?.wav "$EP/voice/"
  cp assets3d/episodes/CS-002/sfx_whoosh.wav assets3d/episodes/CS-002/sfx_impact.wav "$EP/"
  "${F[@]}" -f lavfi -i "aevalsrc='0.8*sin(2*PI*(900-700*t/0.12)*t)*exp(-t*28)':d=0.16:s=48000" -ac 1 "$EP/sfx_pop.wav"
  rm -rf "$EP/poses"
  for pair in $seqs; do
    local e=${pair%%:*} s=${pair##*:}
    mkdir -p "$EP/poses/$e" && cp "build/poses/$code/${e}_$s"/*.png "build/poses/$code/${e}_$s/manifest.json" "$EP/poses/$e/"
  done
  local props
  props=$(python3 - "$code" <<'PY'
import json, sys
code = sys.argv[1]
p = json.load(open(f"build/ranking/{code}/plan.json"))
for e in p["entries"]:
    d = f"assets3d/episodes/{code}/poses/{e['id']}"
    e["dir"] = d
    e["manifest"] = json.load(open(d + "/manifest.json"))
p["dir"] = f"assets3d/episodes/{code}"
print(json.dumps(p))
PY
)
  python3 - "$code" > "$OUT/script.txt" <<'PY'
import json, sys
p = json.load(open(f"build/ranking/{sys.argv[1]}/plan.json"))
print(p["intro"]); [print(e["line"]) for e in p["entries"]]
PY
  docker compose -f infra/compose.yaml --profile render3d run --rm -T render3d render src/index.ts Ranking \
    "out/$name/${name}_sources.mp4" --props="$props" --log=error
  "${F[@]}" -i "$OUT/${name}_sources.mp4" -vf "select='not(mod(n\,30))',scale=216:-1,tile=8x3" -frames:v 1 \
    "$OUT/${name}_sources_contact.png"
  scripts/qc.sh "$OUT/${name}_sources.mp4" --script "$OUT/script.txt" --fix-loudness || true
}

# 0. CS-005 research check: Gemini watches each candidate clip and records what happens, with timestamps.
scripts/director_study.sh --fps 1 \
  https://www.youtube.com/watch?v=yRhRZB-nqOU \
  https://www.youtube.com/watch?v=nIzFnKqx_OE \
  https://www.youtube.com/watch?v=gv2HMRw0BzM \
  https://www.youtube.com/watch?v=1ROaKQ1yCB0 \
  https://www.youtube.com/watch?v=0_29ZrCHe4Q || echo "clip study failed"

render_one CS-004 cs004 "E1:robots E2:faints E3:mayor E4:auntmay E5:ally"
render_one RK-001 rk001 "E1:boxing E2:fanclub E3:framed E4:roommates E5:bestman"
ls -la build/render3d/cs004 build/render3d/rk001

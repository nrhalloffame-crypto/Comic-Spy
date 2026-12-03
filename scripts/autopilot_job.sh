#!/usr/bin/env bash
# Current autopilot step (run by scripts/autopilot.sh on the Mac). Changes with each step; history is in git.
# Step: CS-005 "Top 5 Spider-Man Movie Rescues" (release 001 of the updated Content Formatting Guide), start to finish:
#   0. research check: Gemini watches the five rescue clips and records what happens, with timestamps;
#   1. drawings: Kristen's hook (E6) and close (E7), the five rescues (E1-E5);
#   2. voice (1.25x), render, contact sheet, QC → build/render3d/cs005/cs005.mp4
#   3. the source tags on the videos already made: CS-004 and CS-003 (no drawing, no new speech).
# Docker's disk filled up twice (build cache): the cache is cleared first.
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
# Wait (up to 3 hours) for Docker Desktop to be running: it was stopped to clear its full disk.
for i in $(seq 1 540); do docker info >/dev/null 2>&1 && break; [[ $i == 1 ]] && echo "waiting for Docker…"; sleep 20; done
docker builder prune -af >/dev/null || true
docker image prune -f >/dev/null || true
C=(docker compose -f infra/compose.yaml --profile tools)
F=(docker run --rm -v "$PWD:/w" -w /w --entrypoint ffmpeg comic-spy-render:local -v error -y)
"${C[@]}" build
"${C[@]}" run --rm -T migrate
mkdir -p build/poses build/ranking && chmod a+rwX build/poses build/ranking

# 0. Research check (a few cents): each clip's moments with timestamps → build/render3d/direct/<id>.json
scripts/director_study.sh --fps 1 \
  https://www.youtube.com/watch?v=0_29ZrCHe4Q \
  https://www.youtube.com/watch?v=1ROaKQ1yCB0 \
  https://www.youtube.com/watch?v=gv2HMRw0BzM \
  https://www.youtube.com/watch?v=nIzFnKqx_OE \
  https://www.youtube.com/watch?v=yRhRZB-nqOU || echo "clip study failed (the drawings go ahead)"

# 1. Drawings. A sequence Gemini refuses is retried once; the run stops if one still fails.
failed=()
for e in E6 E7 E1 E2 E3 E4 E5; do
  echo "== poses $e"
  scripts/poses.sh "assets/poses/CS-005/$e.yaml" || scripts/poses.sh "assets/poses/CS-005/$e.yaml" || failed+=("$e")
done
if (( ${#failed[@]} )); then echo "pose drawing failed for: ${failed[*]}"; FAILED_POSES=1; fi

render_one() {  # CODE OUTNAME "E1:seq E2:seq ..." [suffix]
  local code=$1 name=$2 seqs=$3 suffix=${4:-}
  local OUT=build/render3d/$name EP=assets3d/episodes/$code
  mkdir -p "$OUT" "$EP/voice" && chmod a+rwX "$OUT"
  "${C[@]}" run --rm -T -v "$PWD/assets/ranking:/app/assets/ranking:ro" render ranking voice "/app/assets/ranking/$code.yaml"
  rm -f "$EP/voice/"*.wav
  cp build/ranking/$code/voice/*.wav "$EP/voice/"
  rm -f $EP/voice/*-*.wav
  cp assets3d/episodes/CS-002/sfx_whoosh.wav assets3d/episodes/CS-002/sfx_impact.wav "$EP/"
  "${F[@]}" -f lavfi -i "aevalsrc='0.8*sin(2*PI*(900-700*t/0.12)*t)*exp(-t*28)':d=0.16:s=48000" -ac 1 "$EP/sfx_pop.wav"
  rm -rf "$EP/poses"
  for pair in $seqs; do
    local e=${pair%%:*} s=${pair##*:}
    mkdir -p "$EP/poses/$e" && cp "build/poses/$code/${e}_$s"/*.png "build/poses/$code/${e}_$s/manifest.json" "$EP/poses/$e/"
    python3 -c 'import json,sys; [print("file \x27%s\x27" % f["file"]) for f in json.load(open(sys.argv[1]))["frames"]]' \
      "build/poses/$code/${e}_$s/manifest.json" > "build/poses/$code/${e}_$s/order.txt"
    "${F[@]}" -f concat -safe 0 -i "build/poses/$code/${e}_$s/order.txt" -vf "scale=300:-1,tile=7x1" -frames:v 1 \
      "$OUT/sheet_${e}_$s.png" || true
  done
  local props
  props=$(python3 - "$code" <<'PY'
import json, sys
code = sys.argv[1]
p = json.load(open(f"build/ranking/{code}/plan.json"))
def attach(x):
    d = f"assets3d/episodes/{code}/poses/{x['id']}"
    x["dir"] = d
    x["manifest"] = json.load(open(d + "/manifest.json"))
for e in p["entries"]:
    attach(e)
for part in ("hook", "close"):
    if p.get(part) and p[part].get("id"):
        attach(p[part])
p["dir"] = f"assets3d/episodes/{code}"
print(json.dumps(p))
PY
)
  python3 - "$code" > "$OUT/script.txt" <<'PY'
import json, sys
p = json.load(open(f"build/ranking/{sys.argv[1]}/plan.json"))
print(p["intro"]); [print(e["line"]) for e in p["entries"]]
if p.get("close"): print(p["close"]["line"])
PY
  docker compose -f infra/compose.yaml --profile render3d run --rm -T render3d render src/index.ts Ranking \
    "out/$name/${name}${suffix}.mp4" --props="$props" --log=error
  "${F[@]}" -i "$OUT/${name}${suffix}.mp4" -vf "select='not(mod(n\,30))',scale=216:-1,tile=8x3" -frames:v 1 \
    "$OUT/${name}${suffix}_contact.png"
  scripts/qc.sh "$OUT/${name}${suffix}.mp4" --script "$OUT/script.txt" --fix-loudness || true
}

# 2. CS-005
if [[ -z "${FAILED_POSES:-}" ]]; then
  render_one CS-005 cs005 "E6:hook E7:close E1:monument E2:bridgecar E3:tram E4:fire E5:train"
fi

# 3. Source tags on the videos already made
render_one CS-004 cs004 "E1:robots E2:faints E3:mayor E4:auntmay E5:ally" _sources
render_one RK-001 rk001 "E1:boxing E2:fanclub E3:framed E4:roommates E5:bestman" _sources
ls -la build/render3d/cs005 build/render3d/cs004 build/render3d/rk001 || true
[[ -z "${FAILED_POSES:-}" ]]

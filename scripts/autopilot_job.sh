#!/usr/bin/env bash
# Current autopilot step (run by scripts/autopilot.sh on the Mac). Changes with each step; history is in git.
# Step: CS-008 "Top 5 Leonardo Movie Fights" (release 004), fast format with the tight pace (owner, 2026-12-04, from
# CS-006's Studio data): #1 hidden at the start ("GUESS #1?"), 6-word opening, ~2.5 s entries. Draw, voice (Orus
# 1.25x), render, QC, then hold the loudest peak under -1 dBTP → build/render3d/cs008/cs008_final.mp4
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
for i in $(seq 1 540); do docker info >/dev/null 2>&1 && break; [[ $i == 1 ]] && echo "waiting for Docker…"; sleep 20; done
docker builder prune -af >/dev/null || true
docker image prune -f >/dev/null || true
C=(docker compose -f infra/compose.yaml --profile tools)
F=(docker run --rm -v "$PWD:/w" -w /w --entrypoint ffmpeg comic-spy-render:local -v error -y)
"${C[@]}" build
docker compose -f infra/compose.yaml --profile render3d build render3d
"${C[@]}" run --rm -T migrate
mkdir -p build/poses build/ranking && chmod a+rwX build/poses build/ranking

# Round 2: the hidden #1 opening came out pure black (no shapes, a black frame 0); lighter, blurred greyscale
# silhouette. Re-render only, no drawing.
# 1. Drawings (kept from round 1). A refused sequence is retried once; the run stops if one still fails.
for e in E1 E2 E3 E4 E5; do
  [[ -f build/poses/CS-008/${e}_$(case $e in E1) echo donut;; E2) echo rooftop;; E3) echo krang;; E4) echo ras;; E5) echo raph;; esac)/manifest.json ]] || FAILED_POSES="${FAILED_POSES:-} $e"
done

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

# 2. CS-008
if [[ -z "${FAILED_POSES:-}" ]]; then
  render_one CS-008 cs008 "E1:donut E2:rooftop E3:krang E4:ras E5:raph"
  "${F[@]}" -i build/render3d/cs008/cs008.mp4 -c:v copy \
    -af "aformat=channel_layouts=stereo,loudnorm=I=-14:TP=-2:LRA=11,aresample=48000" -ar 48000 -ac 2 \
    -c:a aac -b:a 192k build/render3d/cs008/cs008_final.mp4 || true
else
  echo "drawings failed for:${FAILED_POSES}"
fi
ls -la build/render3d/cs008 || true
[[ -z "${FAILED_POSES:-}" ]]

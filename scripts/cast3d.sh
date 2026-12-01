#!/usr/bin/env bash
# 3D cast (docs/3D_PIPELINE.md, Phase 2). Builds models in the offline Blender container from the recipes in
# assets/cast/cast.yaml, then renders turnarounds in the render3d container.
#
#   scripts/cast3d.sh build                build the Blender image (first time: one download of ~400 MB)
#   scripts/cast3d.sh make [SLUG]          build all cast models (or one) into assets3d/cast/
#   scripts/cast3d.sh turnaround SLUG      4 angles + a noir action still → build/render3d/
#   scripts/cast3d.sh all                  make every model, then every turnaround
#
# Rebuild render3d first if its code changed: scripts/render3d.sh build
set -euo pipefail
cd "$(dirname "$0")/.."

B=(docker compose -f infra/compose.yaml --profile blender)
R=(docker compose -f infra/compose.yaml --profile render3d)
OUT=build/render3d
mkdir -p assets3d/cast "$OUT" && chmod a+rwX assets3d/cast "$OUT" 2>/dev/null || true

open_file() { if [[ "$(uname)" == "Darwin" && -z "${CI:-}" ]]; then open "$1"; fi; }

height_of() {  # slug → model3d.height from cast.yaml
  awk -v slug="$1" '
    $0 ~ "slug: "slug"$" {found=1}
    found && /height:/ {print $2; exit}' assets/cast/cast.yaml
}

slugs() { awk '/model3d:/ {print prev} /- slug:/ {prev=$3}' assets/cast/cast.yaml; }

make_models() {
  if [[ ! -d "assets3d/quaternius/Universal Base Characters[Standard]" ]]; then
    echo "assets3d/quaternius is missing the Quaternius packs (Phase 0)." >&2; exit 1
  fi
  local args=(--cast /cast/cast.yaml --in /in --out /out)
  [[ -n "${1:-}" ]] && args+=(--only "$1")
  rm -f assets3d/cast/manifest.json
  local log="$OUT/cast3d.log" code=0
  "${B[@]}" run --rm -T blender "${args[@]}" >"$log" 2>&1 || code=$?
  grep -E '^\[cast3d\]' "$log" || true
  if [[ $code -ne 0 || ! -s assets3d/cast/manifest.json ]]; then
    echo "model build failed (exit $code). Last lines of $log:" >&2; tail -n 30 "$log" >&2; exit 1
  fi
  echo "models: assets3d/cast/ (fingerprints in assets3d/cast/manifest.json)"
}

turnaround() {
  local slug="$1" h model
  h="$(height_of "$slug")"; model="assets3d/cast/${slug}.glb"
  [[ -s "$model" ]] || { echo "$model not built yet: scripts/cast3d.sh make $slug" >&2; exit 1; }
  for a in 0 90 180 270; do
    "${R[@]}" run --rm -T render3d still src/index.ts Turnaround "out/turn_${slug}_${a}.png" --frame=12 \
      --props="{\"model\":\"$model\",\"height\":$h,\"angle\":$a,\"look\":\"noir\"}" --log=error
  done
  "${R[@]}" run --rm -T render3d still src/index.ts TestShot "out/hero_${slug}.png" --frame=50 \
    --props="{\"look\":\"noir\",\"seconds\":5,\"model\":\"$model\",\"height\":$h}" --log=error
  if docker image inspect comic-spy-render:local >/dev/null 2>&1; then
    docker run --rm -v "$PWD/$OUT:/w" --entrypoint ffmpeg comic-spy-render:local -v error -y \
      -i "/w/turn_${slug}_0.png" -i "/w/turn_${slug}_90.png" -i "/w/turn_${slug}_180.png" \
      -i "/w/turn_${slug}_270.png" -i "/w/hero_${slug}.png" \
      -filter_complex "[0]scale=432:-1[a];[1]scale=432:-1[b];[2]scale=432:-1[c];[3]scale=432:-1[d];[4]scale=432:-1[e];[a][b][c][d][e]hstack=inputs=5" \
      "/w/turnaround_${slug}.png"
    echo "turnaround (front · side · back · side · noir action): $OUT/turnaround_${slug}.png"
    open_file "$OUT/turnaround_${slug}.png"
  else
    echo "stills: $OUT/turn_${slug}_*.png and $OUT/hero_${slug}.png"
  fi
}

case "${1:-help}" in
  build) "${B[@]}" build blender ;;
  make) make_models "${2:-}" ;;
  turnaround) turnaround "${2:?usage: turnaround SLUG}" ;;
  all) make_models; for s in $(slugs); do turnaround "$s"; done ;;
  *) sed -n '2,10p' "$0" ;;
esac

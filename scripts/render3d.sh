#!/usr/bin/env bash
# 3D render engine (docs/3D_PIPELINE.md). Everything runs in the render3d container, offline.
#
#   scripts/render3d.sh build                 build the image (first time ~5–10 min; downloads Chrome + packages)
#   scripts/render3d.sh selftest              Stage 0: same frame rendered twice must match + 5 s speed test
#   scripts/render3d.sh grid [FRAME]          Stage 1: the test shot in 3 looks side by side (default frame 50)
#   scripts/render3d.sh still LOOK [FRAME]    one still: LOOK = toon | ink | noir
#   scripts/render3d.sh video LOOK [SECONDS]  the test shot as an MP4
#
# Output: build/render3d/ (git-ignored). Models come from assets3d/ (read-only).
set -euo pipefail
cd "$(dirname "$0")/.."

C=(docker compose -f infra/compose.yaml --profile render3d)
OUT=build/render3d
mkdir -p "$OUT" && chmod a+rwX "$OUT" 2>/dev/null || true

need_assets() {
  if [[ ! -d "assets3d/quaternius/Universal Base Characters[Standard]" ]]; then
    echo "assets3d/quaternius is missing the Quaternius packs (see docs/3D_PIPELINE.md, Phase 0)." >&2
    exit 1
  fi
}

props() { printf '{"look":"%s","seconds":%s}' "$1" "${2:-5}"; }

still() {  # look frame file
  "${C[@]}" run --rm -T render3d still src/index.ts TestShot "out/$3" --frame="$2" --props="$(props "$1")" --log=error
}

sha() { shasum -a 256 "$1" | cut -c1-16; }

open_file() {
  if [[ "$(uname)" == "Darwin" && -z "${CI:-}" ]]; then open "$1"; fi
}

cmd="${1:-help}"
case "$cmd" in
  build)
    "${C[@]}" build render3d
    ;;
  selftest)
    need_assets
    echo "== Stage 0 · determinism: frame 50 rendered twice"
    still noir 50 selftest_a.png
    still noir 50 selftest_b.png
    a=$(sha "$OUT/selftest_a.png"); b=$(sha "$OUT/selftest_b.png")
    echo "  run 1: $a"
    echo "  run 2: $b"
    if [[ "$a" != "$b" ]]; then echo "FAIL: the two renders differ" >&2; exit 1; fi
    echo "  PASS: identical"
    echo "== Stage 0 · speed: 5 s clip (150 frames) at 1080x1920"
    start=$(date +%s)
    "${C[@]}" run --rm -T render3d render src/index.ts TestShot out/selftest.mp4 --props="$(props noir 5)" --log=error
    secs=$(( $(date +%s) - start ))
    test -s "$OUT/selftest.mp4"
    fps=$(awk -v s="$secs" 'BEGIN { printf "%.2f", (s > 0 ? 150 / s : 0) }')
    est=$(awk -v s="$secs" 'BEGIN { printf "%.1f", s * 8 / 60 }')
    echo "  rendered in ${secs}s (${fps} frames/s, includes start-up) → a 40 s Short ≈ ${est} min"
    echo "  video: $OUT/selftest.mp4"
    open_file "$OUT/selftest.mp4"
    ;;
  grid)
    need_assets
    frame="${2:-50}"
    for l in toon ink noir; do still "$l" "$frame" "grid_$l.png"; echo "  $l: $OUT/grid_$l.png"; done
    if docker image inspect comic-spy-render:local >/dev/null 2>&1; then
      docker run --rm -v "$PWD/$OUT:/w" --entrypoint ffmpeg comic-spy-render:local -v error -y \
        -i /w/grid_toon.png -i /w/grid_ink.png -i /w/grid_noir.png \
        -filter_complex "[0]scale=540:-1[a];[1]scale=540:-1[b];[2]scale=540:-1[c];[a][b][c]hstack=inputs=3" \
        /w/style_grid.png
      echo "style grid (A toon · B ink · C noir): $OUT/style_grid.png"
      open_file "$OUT/style_grid.png"
    else
      open_file "$OUT/grid_toon.png"; open_file "$OUT/grid_ink.png"; open_file "$OUT/grid_noir.png"
    fi
    ;;
  still)
    need_assets
    look="${2:?usage: still LOOK [FRAME]}"; frame="${3:-50}"
    still "$look" "$frame" "still_${look}_${frame}.png"
    echo "$OUT/still_${look}_${frame}.png"; open_file "$OUT/still_${look}_${frame}.png"
    ;;
  video)
    need_assets
    look="${2:?usage: video LOOK [SECONDS]}"; seconds="${3:-5}"
    "${C[@]}" run --rm -T render3d render src/index.ts TestShot "out/test_${look}.mp4" --props="$(props "$look" "$seconds")"
    echo "$OUT/test_${look}.mp4"; open_file "$OUT/test_${look}.mp4"
    ;;
  *)
    sed -n '2,11p' "$0"
    ;;
esac

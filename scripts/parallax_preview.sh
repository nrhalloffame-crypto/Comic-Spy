#!/usr/bin/env bash
# Test 2.5D parallax on an episode: Gemini makes a depth map of each approved panel (about $0.07 each, made once),
# then the render service builds a preview with the panels split into moving depth layers.
#
#   scripts/parallax_preview.sh CS-001
#
# Same approved panels, narration, captions and cue positions as the animatic. A preview only: nothing is
# approved, released or replaced.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ $# -ge 1 ]] || { echo "usage: scripts/parallax_preview.sh CS-001"; exit 1; }
[[ -f .env ]] || { echo ".env not found in $(pwd)"; exit 1; }
set -a; . ./.env; set +a
: "${OPERATOR_LOGIN:?set OPERATOR_LOGIN in .env}"
[[ -s "${VERTEX_KEY_FILE:-}" ]] || { echo "VERTEX_KEY_FILE in .env must point to your key file"; exit 1; }

C=(docker compose -f infra/compose.yaml --profile tools)
echo "== rebuild with the latest code (applies new migrations)"
"${C[@]}" build
"${C[@]}" up -d worker render
mkdir -p build
echo "== depth maps and parallax preview (about 1-2 minutes)"
"${C[@]}" run --rm -T render render parallax-preview "$1" --as "$OPERATOR_LOGIN"

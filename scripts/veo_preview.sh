#!/usr/bin/env bash
# Test Veo-animated panels: Veo turns each approved panel into a short clip (about $0.64 per 8-second clip, made once),
# then the render service builds a preview with those clips. Panels you don't animate use parallax or the push-in.
#
#   scripts/veo_preview.sh CS-001                 # all five panels (about $3.20)
#   scripts/veo_preview.sh CS-001 --panel P4      # just the reveal (about $0.64)
#
# Same approved panels, narration, captions and cue positions as the animatic. A preview only: nothing is
# approved, released or replaced.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ $# -ge 1 ]] || { echo "usage: scripts/veo_preview.sh CS-001"; exit 1; }
[[ -f .env ]] || { echo ".env not found in $(pwd)"; exit 1; }
set -a; . ./.env; set +a
: "${OPERATOR_LOGIN:?set OPERATOR_LOGIN in .env}"
[[ -s "${VERTEX_KEY_FILE:-}" ]] || { echo "VERTEX_KEY_FILE in .env must point to your key file"; exit 1; }

C=(docker compose -f infra/compose.yaml --profile tools)
echo "== rebuild with the latest code (applies new migrations)"
"${C[@]}" build
"${C[@]}" up -d worker render
mkdir -p build
echo "== Veo is animating (about 1-3 minutes per clip), then the preview renders"
CODE="$1"; shift
"${C[@]}" run --rm -T render render veo-preview "$CODE" --as "$OPERATOR_LOGIN" "$@"

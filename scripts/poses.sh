#!/usr/bin/env bash
# Stop-motion poses (docs/STOP_MOTION.md): Gemini draws a sequence's key poses in the house style.
#
#   scripts/poses.sh assets/poses/CS-002_P2.yaml            draw the frames not drawn yet
#   scripts/poses.sh assets/poses/CS-002_P2.yaml --redo k3  redraw key 3 and what depends on it (k3! = only it)
#
# After drawing, every pose is compared with its neighbours and the ones that jump are redrawn (app/control/consistency.py).
#
# Runs in the render service (the only one with the Vertex key). About $0.07 per pose; counts toward
# IMAGE_SPEND_LIMIT_USD with every other image request. Output: build/poses/<CODE>/<PANEL>_<sequence>/.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ $# -ge 1 ]] || { echo "usage: scripts/poses.sh assets/poses/<CODE>_<PANEL>.yaml [--redo N]"; exit 1; }
[[ -f .env ]] || { echo ".env not found in $(pwd)"; exit 1; }
set -a; . ./.env; set +a
[[ -s "${VERTEX_KEY_FILE:-}" ]] || { echo "VERTEX_KEY_FILE in .env must point to your key file"; exit 1; }
SEQ="$1"; shift
C=(docker compose -f infra/compose.yaml --profile tools)
"${C[@]}" build                       # app image too: it carries the migrations
"${C[@]}" run --rm -T migrate          # apply new migrations (e.g. 0027 pose_frames)
"${C[@]}" up -d render
RUN=("${C[@]}" run --rm -T -v "$PWD/assets/poses:/app/assets/poses:ro" render poses)
"${RUN[@]}" generate "/app/$SEQ" "$@"
# Consistency check: compare each pose with its neighbours, redraw the ones that jump (twice at most), report the rest.
"${RUN[@]}" check "/app/$SEQ"

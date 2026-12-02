#!/usr/bin/env bash
# A film director's shot-by-shot study of YouTube Shorts (app/control/director.py).
#
#   scripts/director_study.sh https://www.youtube.com/shorts/ID [more URLs…] [--fps 4] [--redo]
#
# Gemini on Vertex watches each Short (Google fetches it; nothing is downloaded). A few cents each, capped at $3 a run.
# Output: build/render3d/direct/<id>.json
set -euo pipefail
cd "$(dirname "$0")/.."
[[ $# -ge 1 ]] || { echo "usage: scripts/director_study.sh URL [URL…] [--fps N] [--redo]"; exit 1; }
[[ -f .env ]] || { echo ".env not found in $(pwd)"; exit 1; }
set -a; . ./.env; set +a
[[ -s "${VERTEX_KEY_FILE:-}" ]] || { echo "VERTEX_KEY_FILE in .env must point to your key file"; exit 1; }
mkdir -p build/render3d/direct && chmod a+rwX build/render3d/direct
C=(docker compose -f infra/compose.yaml --profile tools)
"${C[@]}" build render
"${C[@]}" run --rm -T render references direct "$@"

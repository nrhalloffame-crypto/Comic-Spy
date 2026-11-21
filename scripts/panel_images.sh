#!/usr/bin/env bash
# Draw the current storyboard's five panels with Gemini on Vertex AI, then build a page to look at them.
#
#   scripts/panel_images.sh CS-001                 # every panel that has no image waiting or approved
#   scripts/panel_images.sh CS-001 --panel P3      # redraw one panel
#
# Runs inside the render service, the only service that holds the Vertex key. About $0.07 per image
# from the Google Cloud credit. Comic Spy stops at IMAGE_SPEND_LIMIT_USD (all image requests ever) and
# MAX_IMAGE_ATTEMPTS_PER_PANEL (per storyboard revision); Google's $70/month cap sits above both.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ $# -ge 1 ]] || { echo "usage: scripts/panel_images.sh CS-001 [--panel P1 ...]"; exit 1; }
[[ -f .env ]] || { echo ".env not found in $(pwd)"; exit 1; }
set -a; . ./.env; set +a
: "${OPERATOR_LOGIN:?set OPERATOR_LOGIN in .env}"
: "${OPERATOR_PASSWORD:?set OPERATOR_PASSWORD in .env}"
: "${GOOGLE_CLOUD_PROJECT:?set GOOGLE_CLOUD_PROJECT in .env}"
[[ -s "${VERTEX_KEY_FILE:-}" ]] || { echo "VERTEX_KEY_FILE in .env must point to your key file"; exit 1; }
CODE="$1"; shift

C=(docker compose -f infra/compose.yaml --profile tools)
ME="postgresql://${OPERATOR_LOGIN}:${OPERATOR_PASSWORD}@db:5432/comicspy"

echo "== rebuild with the latest code (applies new migrations)"
"${C[@]}" build
"${C[@]}" up -d worker render

echo "== Gemini is drawing $CODE (about 10-30 seconds per panel)"
"${C[@]}" run --rm -T render images generate "$CODE" --as "$OPERATOR_LOGIN" "$@"

echo
echo "== building the review page"
mkdir -p build
"${C[@]}" run --rm -T -e DATABASE_URL="$ME" cli images sheet "$CODE"
echo "approve: cs images approve $CODE P1 --attempt 1    reject: cs images reject $CODE P1 --attempt 1 --note \"...\""

#!/usr/bin/env bash
# Render the episode's animatic from its approved panels and Kristen's voice, then copy it to your Mac.
#
#   scripts/animatic.sh CS-001
#
# The render service reads each narration line in Kristen's voice (about a cent per Short, reused on re-renders),
# asks Gemini where arrows and circles go (fractions of a cent), and builds the 1080x1920 video with FFmpeg.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ $# -ge 1 ]] || { echo "usage: scripts/animatic.sh CS-001"; exit 1; }
[[ -f .env ]] || { echo ".env not found in $(pwd)"; exit 1; }
set -a; . ./.env; set +a
: "${OPERATOR_LOGIN:?set OPERATOR_LOGIN in .env}"
: "${OPERATOR_PASSWORD:?set OPERATOR_PASSWORD in .env}"
CODE="$1"

C=(docker compose -f infra/compose.yaml --profile tools)
ME="postgresql://${OPERATOR_LOGIN}:${OPERATOR_PASSWORD}@db:5432/comicspy"
CS=("${C[@]}" run --rm -T -e DATABASE_URL="$ME" cli)

echo "== rebuild with the latest code (applies new migrations)"
"${C[@]}" build
"${C[@]}" up -d worker render

echo "== starting the $CODE animatic"
"${CS[@]}" render animatic "$CODE" --as "$OPERATOR_LOGIN"

echo "== rendering (narration, cues and video: about 1-3 minutes)"
"${CS[@]}" render wait "$CODE" --stage animatic --timeout 900

echo
"${CS[@]}" render fetch "$CODE" --kind animatic

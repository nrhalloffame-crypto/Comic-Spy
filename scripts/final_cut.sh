#!/usr/bin/env bash
# Approve the animatic you watched, render the final cut, let Agent 4 (Gemini) watch it, and copy it to your Mac.
#
#   scripts/final_cut.sh CS-001
#
# The final cut reuses the approved animatic's narration and cue positions, so it costs nothing new to render;
# the review costs about a cent. If the review passes, `cs pending` shows the cut waiting for your approval.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ $# -ge 1 ]] || { echo "usage: scripts/final_cut.sh CS-001"; exit 1; }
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

echo "== approving the $CODE animatic you watched"
"${CS[@]}" render approve "$CODE" --as "$OPERATOR_LOGIN"

echo "== rendering the final cut"
"${CS[@]}" render wait "$CODE" --stage render --timeout 900
"${CS[@]}" render fetch "$CODE" --kind final

echo "== Agent 4 is watching the final cut"
if "${CS[@]}" render wait "$CODE" --stage editorial_final --timeout 600; then
  echo
  echo "Passed. Waiting for your approval:"
  "${CS[@]}" pending
else
  echo
  echo "Agent 4 asked for changes (above). Fix them, then re-render."
fi

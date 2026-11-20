#!/usr/bin/env bash
# Study the five inspiration Shorts (CS-REF-01…05 in FORMAT_PLAYBOOK.md) with Gemini on Vertex AI,
# then list the proposed moments for your review.
#
#   scripts/reference_study.sh                 # all five
#   scripts/reference_study.sh --only CS-REF-02
#
# Runs inside the render service, the only service that holds the Vertex key. Google fetches each
# YouTube video itself; nothing is downloaded. Cost is a few cents per Short, from the Google Cloud
# credit, under the $70/month Vertex AI spend cap.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ -f .env ]] || { echo ".env not found in $(pwd)"; exit 1; }
set -a; . ./.env; set +a
: "${OPERATOR_LOGIN:?set OPERATOR_LOGIN in .env}"
: "${OPERATOR_PASSWORD:?set OPERATOR_PASSWORD in .env}"
: "${GOOGLE_CLOUD_PROJECT:?set GOOGLE_CLOUD_PROJECT in .env}"
[[ -s "${VERTEX_KEY_FILE:-}" ]] || { echo "VERTEX_KEY_FILE in .env must point to your key file"; exit 1; }

C=(docker compose -f infra/compose.yaml --profile tools)
ME="postgresql://${OPERATOR_LOGIN}:${OPERATOR_PASSWORD}@db:5432/comicspy"

echo "== rebuild with the latest code"
"${C[@]}" build
"${C[@]}" up -d render

echo "== Gemini is watching the inspiration Shorts (about a minute each)"
"${C[@]}" run --rm -T render references study "$@"

echo
echo "== proposed moments (approve with: cs references approve <ID> …, or --all-proposed)"
"${C[@]}" run --rm -T -e DATABASE_URL="$ME" cli references list --status proposed

#!/usr/bin/env bash
# Approve the exact final cut and upload it to YouTube as a PRIVATE video.
#
#   scripts/release_private.sh CS-001 RENDER_ID SHA256                    # both from `cs pending`
#   scripts/release_private.sh CS-001 RENDER_ID SHA256 "Your chosen title"  # your title (else Agent 2's option 1)
#
# Nothing becomes public: the video is private until you change it in YouTube Studio.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ $# -eq 3 || $# -eq 4 ]] || { echo "usage: scripts/release_private.sh CS-001 RENDER_ID SHA256 [\"title\"]  (from cs pending)"; exit 1; }
[[ -f .env ]] || { echo ".env not found in $(pwd)"; exit 1; }
set -a; . ./.env; set +a
: "${OPERATOR_LOGIN:?set OPERATOR_LOGIN in .env}"
: "${OPERATOR_PASSWORD:?set OPERATOR_PASSWORD in .env}"
: "${YOUTUBE_CHANNEL_ID:?run scripts/youtube_connect.sh first}"
[[ -s "${PUBLISHER_CREDENTIALS_FILE:-}" ]] || { echo "run scripts/youtube_connect.sh first"; exit 1; }
CODE="$1"; RENDER="$2"; SHA="$3"; TITLE="${4:-}"

C=(docker compose -f infra/compose.yaml --profile tools --profile publish)
ME="postgresql://${OPERATOR_LOGIN}:${OPERATOR_PASSWORD}@db:5432/comicspy"
CS=("${C[@]}" run --rm -T -e DATABASE_URL="$ME" cli)

echo "== rebuild and start the publisher"
"${C[@]}" build
"${C[@]}" up -d worker render publisher

echo "== approving render $RENDER of $CODE for release"
"${CS[@]}" approve "$CODE" --render "$RENDER" --sha256 "$SHA" ${TITLE:+--title "$TITLE"}

echo "== uploading as a private video"
"${CS[@]}" render wait "$CODE" --stage publish --timeout 1200
"${CS[@]}" release show "$CODE"

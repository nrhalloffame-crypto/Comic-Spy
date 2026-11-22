#!/usr/bin/env bash
# Re-index what agents are briefed with: the Format Playbook, the plan docs, approved lessons, episode notes,
# editor notes and defects, and agents' work summaries. Then show what's indexed.
#
#   scripts/knowledge_sync.sh                 # after approving lessons, editing the playbook, or finishing a Short
#   scripts/knowledge_sync.sh --no-embed      # keyword search only (no Vertex calls)
#
# Runs inside the render service, the only service that holds the Vertex key, because meaning search needs
# text embeddings. Unchanged passages are skipped. The first run embeds every passage plus a search for each
# episode and agent (about 900 short requests, a few minutes, roughly a cent); later runs only what changed.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ -f .env ]] || { echo ".env not found in $(pwd)"; exit 1; }
set -a; . ./.env; set +a
: "${OPERATOR_LOGIN:?set OPERATOR_LOGIN in .env}"
: "${OPERATOR_PASSWORD:?set OPERATOR_PASSWORD in .env}"
if [[ " $* " != *" --no-embed "* ]]; then
  : "${GOOGLE_CLOUD_PROJECT:?set GOOGLE_CLOUD_PROJECT in .env}"
  [[ -s "${VERTEX_KEY_FILE:-}" ]] || { echo "VERTEX_KEY_FILE in .env must point to your key file"; exit 1; }
fi

C=(docker compose -f infra/compose.yaml --profile tools)
ME="postgresql://${OPERATOR_LOGIN}:${OPERATOR_PASSWORD}@db:5432/comicspy"

echo "== rebuild with the latest code (applies new migrations)"
"${C[@]}" build
"${C[@]}" up -d worker render

echo "== indexing"
"${C[@]}" run --rm -T -e DATABASE_URL="$ME" render knowledge sync "$@"

echo
echo "== what's indexed"
"${C[@]}" run --rm -T -e DATABASE_URL="$ME" cli knowledge status
echo
echo "try:   cs knowledge ask \"caption covers the face\" --stage script --episode CS-001"
echo "review lessons:   cs lessons list"

#!/usr/bin/env bash
# Gemini-TTS voices read the same script in Kristen's style, then a page plays them so you can pick one.
#
#   scripts/voice_samples.sh                       # six voices read a short intro
#   scripts/voice_samples.sh --episode CS-001      # ... read CS-001's narration instead (real pacing)
#   scripts/voice_samples.sh --voice Zephyr --voice Autonoe    # other voices
#
# Runs inside the render service, the only service that holds the Vertex key. About $0.01-0.02 per sample
# from the Google Cloud credit; Comic Spy stops at VOICE_SPEND_LIMIT_USD.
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

echo "== rebuild with the latest code (applies new migrations)"
"${C[@]}" build
"${C[@]}" up -d worker render

echo "== Gemini voices are reading (a few seconds each)"
"${C[@]}" run --rm -T render voice samples --as "$OPERATOR_LOGIN" "$@"

echo
echo "== building the listening page"
mkdir -p build
"${C[@]}" run --rm -T -e DATABASE_URL="$ME" cli voice sheet
echo "pick one: cs voice approve Sulafat    not right: cs voice reject Kore --note \"...\""

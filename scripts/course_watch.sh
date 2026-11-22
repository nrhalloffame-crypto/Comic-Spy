#!/usr/bin/env bash
# Animation course, Phase 2: Gemini watches the approved Pixar in a Box videos and records study notes.
#
#   scripts/course_watch.sh                     # every video without notes (core modules first, then reference)
#   scripts/course_watch.sh --module M3         # one module
#   scripts/course_watch.sh --limit 5           # a small first run to check the notes
#
# Runs inside the render service, the only service that holds the Vertex key. Google fetches each YouTube video
# itself; nothing is downloaded. All 189 videos (9 h 51 min) should cost about $4; viewings stop at
# COURSE_SPEND_LIMIT_USD (default $15, all viewings ever). Safe to stop and re-run: it continues where it stopped.
# At the end the notes are written to build/course/M1.md … M6.md and reference.md.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ -f .env ]] || { echo ".env not found in $(pwd)"; exit 1; }
set -a; . ./.env; set +a
: "${GOOGLE_CLOUD_PROJECT:?set GOOGLE_CLOUD_PROJECT in .env}"
[[ -s "${VERTEX_KEY_FILE:-}" ]] || { echo "VERTEX_KEY_FILE in .env must point to your key file"; exit 1; }

C=(docker compose -f infra/compose.yaml --profile tools)

echo "== rebuild with the latest code (applies new migrations)"
"${C[@]}" build
"${C[@]}" up -d render

echo "== Gemini is watching (about 4 videos at a time)"
"${C[@]}" run --rm -T render course watch "$@"

echo
echo "== progress"
"${C[@]}" run --rm -T render course status
"${C[@]}" run --rm -T render course export
echo
echo "notes: open build/course/M3.md (one file per module)"

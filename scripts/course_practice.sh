#!/usr/bin/env bash
# Animation course, Phase 4 practice: the agents remake an episode's motion with one module's cards.
#
#   scripts/course_practice.sh CS-001            # module M3 (Animation)
#   scripts/course_practice.sh CS-001 M3         # run it again: Agent 2 gets Agent 4's grade as feedback (the redo)
#
# 1. Agent 2 (Claude, worker service) writes a motion plan per panel and reports on every card.
# 2. Agent 3 (render service) re-renders the current storyboard with that plan: eased moves that wait and settle,
#    cues that settle in. Reuses approved panels, depth maps, narration and cue positions: nothing paid for.
# 3. Agent 4 (Gemini, render service) watches it and grades it card by card.
# A practice video only: the episode's real renders, reviews and approvals are untouched. About 5 cents a run.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ $# -ge 1 ]] || { echo "usage: scripts/course_practice.sh CS-001 [M3]"; exit 1; }
[[ -f .env ]] || { echo ".env not found in $(pwd)"; exit 1; }
set -a; . ./.env; set +a
: "${ANTHROPIC_API_KEY:?set ANTHROPIC_API_KEY in .env}"
: "${GOOGLE_CLOUD_PROJECT:?set GOOGLE_CLOUD_PROJECT in .env}"
[[ -s "${VERTEX_KEY_FILE:-}" ]] || { echo "VERTEX_KEY_FILE in .env must point to your key file"; exit 1; }
CODE="$1"; MODULE="${2:-M3}"

C=(docker compose -f infra/compose.yaml --profile tools)

echo "== rebuild with the latest code (applies new migrations)"
"${C[@]}" build
"${C[@]}" up -d worker render

echo "== Agent 2 plans the motion ($MODULE cards)"
"${C[@]}" run --rm -T worker course practice-plan "$CODE" --module "$MODULE"

echo "== Agent 3 renders the practice video (a few minutes)"
"${C[@]}" run --rm -T render course practice-render "$CODE" --module "$MODULE"

echo "== Agent 4 grades it"
"${C[@]}" run --rm -T render course practice-grade "$CODE" --module "$MODULE"

echo
echo "watch: open build/renders/$CODE/compare-$MODULE-*.mp4   (current cut | practice, side by side)"
echo "       open build/renders/$CODE/practice-$MODULE-*.mp4"

#!/usr/bin/env bash
# Animation course, Phase 4 practice: the agents remake an episode's motion with one module's cards.
#
#   scripts/course_practice.sh CS-001            # module M3 (Animation)
#   scripts/course_practice.sh CS-001 M3         # run it again: Agent 2 gets Agent 4's grade as feedback (the redo)
#
# 1. Agent 2 (Claude, worker service) writes a motion plan per panel and reports on every card.
# 2. Agent 3 (render service) finds what each aimed move travels to, makes up to two Veo clips the plan asks for
#    (about $0.08 per second, reused when unchanged), and renders: eased moves that wait and settle, cues that
#    settle in. Reuses approved panels, depth maps, narration and cue positions.
# 3. Agent 4 (Gemini, render service) grades it card by card and says whether it beats the current cut.
# A practice video only: the episode's real renders, reviews and approvals are untouched. About $1 a run with
# two new clips; a few cents when the clips are reused.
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

echo "== Agent 3 aims the moves, makes the clips and renders (several minutes)"
"${C[@]}" run --rm -T render course practice-render "$CODE" --module "$MODULE"

echo "== Agent 4 grades it"
"${C[@]}" run --rm -T render course practice-grade "$CODE" --module "$MODULE"

echo
VIDEO=$(ls -t build/renders/"$CODE"/practice-"$MODULE"-*.mp4 2>/dev/null | head -1)
echo "watch: open $VIDEO"
echo "scorecard: build/course/practice-$CODE-$MODULE-a*.md"

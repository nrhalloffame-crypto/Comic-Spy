#!/usr/bin/env bash
# Animation course, Phase 4 practice: the agents remake an episode's motion with one module's cards.
#
#   scripts/course_practice.sh CS-001            # module M3 (Animation)
#   scripts/course_practice.sh CS-001 M3         # run it again: Agent 2 gets Agent 4's grade as feedback (the redo)
#
# 1. Agent 2 (Claude, worker service) writes a motion-comic shot list: per panel a transition and 1-4 beats, each
#    tied to a phrase Kristen says (camera move to something in the art, optional speed lines, impact burst or
#    sound word), and reports on every card.
#    In every panel Kristen isn't drawn in (P2-P4 on most Shorts), Agent 2 also stages her walking through it:
#    where she enters, what she looks at or points to as she names it, and what she must never cover.
# 2. Agent 3 (render service): Veo animates every panel's characters from the approved art (each clip checked
#    for warped faces, glasses or lettering; a failed clip falls back to the still panel). Where Kristen walks
#    through, Veo makes an 8-second shot from the panel's art and her approved reference poses (checked that she
#    looks like herself, walks like a cat and covers nothing). Then it finds each target in the art and renders
#    word-timed camera moves, comic effects, borders, transitions and narration boxes over the moving pictures.
# 3. Agent 4 (Gemini, render service) grades every card and the comic checks, and says whether it beats the
#    current cut.
# A practice video only: the episode's real renders, reviews and approvals are untouched. About $3-4 a run (five
# Veo clips, $0.80 per 8 seconds); clips are reused when Agent 2's directions don't change.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ $# -ge 1 ]] || { echo "usage: scripts/course_practice.sh CS-001 [M3|M7]"; exit 1; }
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

echo "== Agent 2 writes the shot list ($MODULE cards)"
"${C[@]}" run --rm -T worker course practice-plan "$CODE" --module "$MODULE"

echo "== Agent 3 animates the characters, checks the clips and renders (10-20 minutes)"
"${C[@]}" run --rm -T render course practice-render "$CODE" --module "$MODULE"

echo "== Agent 4 grades it"
"${C[@]}" run --rm -T render course practice-grade "$CODE" --module "$MODULE"

echo
VIDEO=$(ls -t build/renders/"$CODE"/practice-"$MODULE"-*.mp4 2>/dev/null | head -1)
echo "watch: open $VIDEO"
echo "scorecard: build/course/practice-$CODE-$MODULE-a*.md"

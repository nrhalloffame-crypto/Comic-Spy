#!/usr/bin/env bash
# Animation course, Phase 4 practice: the agents remake an episode's motion with one module's cards.
#
#   scripts/course_practice.sh CS-001            # module M3 (Animation)
#   scripts/course_practice.sh CS-001 M7         # module M7 (Host on location; briefs the M3 cards too)
#   scripts/course_practice.sh CS-001 M7 veo     # also animate the other panels' characters with Veo
#   Run it again for the redo: Agent 2 gets Agent 4's grade as feedback.
#
# 1. Agent 2 (Claude, worker service) writes a motion-comic shot list: per panel a transition and 1-4 beats, each
#    tied to a phrase Kristen says (camera move to something in the art, optional speed lines, impact burst or
#    sound word), and reports on every card. In every panel Kristen isn't drawn in (P2-P4 on most Shorts) it
#    stages her walking through: where she enters, where she stops and the pose she holds.
# 2. Agent 3 (render service): Kristen walks in as a cut-out from her approved pose set (owner's reference
#    collection), drawn onto the panel's own art, and stops clear of the evidence. With "veo", Veo also animates
#    the other panels' characters (each clip checked; a warped one gets one calmer try, then the still panel).
#    Then it finds each target in the art and renders word-timed camera moves, comic effects, borders,
#    transitions and narration boxes.
# 3. Agent 4 (Gemini, render service) grades every card and the comic checks, and says whether it beats the
#    current cut.
# A practice video only: the episode's real renders, reviews and approvals are untouched. Without Veo a run costs
# about $0.30 (Claude and Gemini); with Veo add $0.80 per 8-second clip, within VIDEO_SPEND_LIMIT_USD.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ $# -ge 1 ]] || { echo "usage: scripts/course_practice.sh CS-001 [M3|M7] [veo]"; exit 1; }
[[ -f .env ]] || { echo ".env not found in $(pwd)"; exit 1; }
set -a; . ./.env; set +a
: "${ANTHROPIC_API_KEY:?set ANTHROPIC_API_KEY in .env}"
: "${GOOGLE_CLOUD_PROJECT:?set GOOGLE_CLOUD_PROJECT in .env}"
[[ -s "${VERTEX_KEY_FILE:-}" ]] || { echo "VERTEX_KEY_FILE in .env must point to your key file"; exit 1; }
CODE="$1"; MODULE="${2:-M3}"; VEO=""; [[ "${3:-}" == "veo" ]] && VEO=1

C=(docker compose -f infra/compose.yaml --profile tools)

echo "== rebuild with the latest code (applies new migrations)"
"${C[@]}" build
"${C[@]}" up -d worker render

echo "== Agent 2 writes the shot list ($MODULE cards)"
"${C[@]}" run --rm -T worker course practice-plan "$CODE" --module "$MODULE"

echo "== Agent 3 walks Kristen through her panels and renders (a few minutes; longer with veo)"
"${C[@]}" run --rm -T render course practice-render "$CODE" --module "$MODULE" ${VEO:+--veo}

echo "== Agent 4 grades it"
"${C[@]}" run --rm -T render course practice-grade "$CODE" --module "$MODULE"

echo
VIDEO=$(ls -t build/renders/"$CODE"/practice-"$MODULE"-*.mp4 2>/dev/null | head -1)
echo "watch: open $VIDEO"
echo "scorecard: build/course/practice-$CODE-$MODULE-a*.md"

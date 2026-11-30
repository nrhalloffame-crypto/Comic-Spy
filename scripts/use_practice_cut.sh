#!/usr/bin/env bash
# Use a practice video as a Short's final cut, unchanged, then let Agent 4 review it.
#
#   scripts/use_practice_cut.sh CS-001 practice-M3-a4-20261122-144207.mp4
#
# The file must be in build/renders/<code>/ (where practice runs save them). The render service stores the exact
# file, records it as the new final cut (the old one stays in history) and queues Agent 4's final review. If it
# passes, approve it in the Production Station's Approvals tab (or scripts/release_private.sh). Free; Agent 4's
# review costs a few cents of Google Cloud. The Production Station's Agent 3 tab has a button for the same thing.
set -euo pipefail
cd "$(dirname "$0")/.."
CODE="${1:?usage: scripts/use_practice_cut.sh CS-001 practice-....mp4}"
FILE="$(basename "${2:?usage: scripts/use_practice_cut.sh CS-001 practice-....mp4}")"
[[ -f "build/renders/$CODE/$FILE" ]] || { echo "build/renders/$CODE/$FILE not found"; exit 1; }
[[ -f .env ]] || { echo ".env not found in $(pwd)"; exit 1; }
set -a; . ./.env; set +a
C=(docker compose -f infra/compose.yaml)
"${C[@]}" build
"${C[@]}" up -d worker render
"${C[@]}" run --rm -T render render use-practice "$CODE" "$FILE" --as "${OPERATOR_LOGIN:-editor}"
echo "Agent 4 reviews it within a minute or two; watch the Production Station's Agent 4 tab, or run:"
echo "  docker compose -f infra/compose.yaml --profile tools run --rm -T cli pending"

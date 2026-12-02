#!/usr/bin/env bash
# Current autopilot step (run by scripts/autopilot.sh on the Mac). Changes with each step; history is in git.
# Step: start CS-003 ("How the movie makes Flash the first person to test Peter's powers", slate #3) with live
# research (Agent 1: approved sites + Claude). Stops at the research brief: confirming its claims is the editor's.
# → build/render3d/cs003/research.txt
set -euo pipefail
cd "$(dirname "$0")/.."
[[ -f .env ]] || { echo ".env not found"; exit 1; }
set -a; . ./.env; set +a
: "${OPERATOR_LOGIN:?}" "${OPERATOR_PASSWORD:?}"
OUT=build/render3d/cs003
mkdir -p "$OUT"
C=(docker compose -f infra/compose.yaml --profile tools)
ME="postgresql://${OPERATOR_LOGIN}:${OPERATOR_PASSWORD}@db:5432/comicspy"
cli() { "${C[@]}" run --rm -T -e DATABASE_URL="$ME" cli "$@"; }

"${C[@]}" build
"${C[@]}" up -d --wait db storage
"${C[@]}" run --rm -T migrate
cli seed   # idempotent: imports the slate, never clears production state

if cli jobs list --episode CS-003 2>/dev/null | awk '$3=="research"' | grep -q .; then
  echo "CS-003 research already started"
else
  cli research start CS-003
fi
"${C[@]}" up -d scheduler worker render

deadline=$((SECONDS + 900))
until status=$(cli jobs list --episode CS-003 | awk '$3=="research"{print $4}' | tail -1) \
      && [[ "$status" == "blocked" || "$status" == "succeeded" || "$status" == "exhausted" ]]; do
  (( SECONDS < deadline )) || { echo "research timed out"; cli jobs list --episode CS-003; exit 1; }
  sleep 10
done
cli jobs list --episode CS-003 | tee "$OUT/jobs.txt"
cli research show CS-003 | tee "$OUT/research.txt"

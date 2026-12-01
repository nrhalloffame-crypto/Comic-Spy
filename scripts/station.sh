#!/usr/bin/env bash
# Start the Production Station and open it: http://localhost:8800
#
#   scripts/station.sh          # build with the latest code, start the stack and the station, open the browser
#   scripts/station.sh --stop   # stop the station (the rest of the stack keeps running)
#
# The station signs in to the database as you (OPERATOR_LOGIN / OPERATOR_PASSWORD in .env, a login with the
# operator and editor roles), so every approval and note records you. It listens on this Mac only. It holds no
# provider keys except ANTHROPIC_API_KEY for the Claude chat tab; drawing panels is done by the render service.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ -f .env ]] || { echo ".env not found in $(pwd)"; exit 1; }
set -a; . ./.env; set +a    # your login and keys for Docker Compose; never printed
C=(docker compose -f infra/compose.yaml --profile station)

if [[ "${1:-}" == "--stop" ]]; then
  "${C[@]}" stop station
  exit 0
fi
: "${OPERATOR_LOGIN:?set OPERATOR_LOGIN in .env (your database login with the operator and editor roles)}"
: "${OPERATOR_PASSWORD:?set OPERATOR_PASSWORD in .env}"
[[ -n "${ANTHROPIC_API_KEY:-}" ]] || echo "note: ANTHROPIC_API_KEY isn't set, so the Claude chat tab stays off"

echo "== build with the latest code (applies new migrations)"
"${C[@]}" build
# The render service carries out the station's drawing requests, so it restarts with the new code too.
"${C[@]}" up -d worker render station
# Agent 5 uploads approved cuts (privately) only while the publisher runs; it holds the YouTube sign-in.
if [[ -n "${PUBLISHER_CREDENTIALS_FILE:-}" && -f "${PUBLISHER_CREDENTIALS_FILE/#\~/$HOME}" ]]; then
  docker compose -f infra/compose.yaml --profile publish up -d publisher
else
  echo "note: YouTube isn't connected (scripts/youtube_connect.sh), so approved cuts wait until it is"
fi

echo "== waiting for the station"
for _ in $(seq 1 30); do
  if curl -fsS -o /dev/null http://localhost:8800/; then
    echo "Production Station is running: http://localhost:8800"
    command -v open >/dev/null && open http://localhost:8800
    exit 0
  fi
  sleep 1
done
echo "the station didn't answer; its log:"
"${C[@]}" logs --tail 40 station
exit 1

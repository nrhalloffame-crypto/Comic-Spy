#!/usr/bin/env bash
# Section 1.3 on the real local stack: trace the synthetic CS-001 fixture through the Compose
# services (PostgreSQL, MinIO, scheduler, production worker, render worker, publisher).
#
#   OPERATOR_LOGIN=you OPERATOR_PASSWORD='…' scripts/trace_fixture.sh          # asks before approving
#   OPERATOR_LOGIN=ci OPERATOR_PASSWORD='…' scripts/trace_fixture.sh --yes --fresh
#
# Your login gets the operator and editor roles (decision 0001: you do both). --fresh wipes the
# local volumes first; the fixture marks CS-001 as started, so trace a fresh stack.
set -euo pipefail
cd "$(dirname "$0")/.."

YES=false; FRESH=false
for arg in "$@"; do
  case "$arg" in --yes) YES=true ;; --fresh) FRESH=true ;; *) echo "unknown option $arg"; exit 2 ;; esac
done
: "${OPERATOR_LOGIN:?set OPERATOR_LOGIN (your database login)}"
: "${OPERATOR_PASSWORD:?set OPERATOR_PASSWORD}"
TIMEOUT=${TRACE_TIMEOUT:-300}

C=(docker compose -f infra/compose.yaml --profile publish --profile tools)
ME="postgresql://${OPERATOR_LOGIN}:${OPERATOR_PASSWORD}@db:5432/comicspy"
cli() { "${C[@]}" run --rm -T -e DATABASE_URL="$ME" cli "$@"; }

if $FRESH; then "${C[@]}" down -v --remove-orphans; fi
# Containers run as non-root users; let them write fixture notes into the repo's vault (Linux hosts).
mkdir -p vault/episodes vault/lessons && chmod -R a+rwX vault 2>/dev/null || true

echo "== build images and start database + storage"
"${C[@]}" build
"${C[@]}" up -d --wait db storage
"${C[@]}" run --rm storage-init

echo "== migrate and create service logins"
"${C[@]}" run --rm migrate
"${C[@]}" run --rm -T -e OPERATOR_PASSWORD="$OPERATOR_PASSWORD" cli \
  access add "$OPERATOR_LOGIN" --role operator --role editor --password-env OPERATOR_PASSWORD
cli access whoami

echo "== seed pilot data and queue the fixture episode (as ${OPERATOR_LOGIN})"
cli seed
cli trace start CS-001

echo "== start scheduler, workers and publisher"
"${C[@]}" up -d scheduler worker render publisher

echo "== waiting for the final cut to pass Editorial"
deadline=$((SECONDS + TIMEOUT))
until line=$(cli pending | grep '^CS-001'); do
  if (( SECONDS > deadline )); then echo "timed out"; cli jobs list --episode CS-001; exit 1; fi
  sleep 5
done
render_id=$(awk '{print $3}' <<<"$line"); sha=$(awk '{print $5}' <<<"$line")
cli pending
if ! $YES; then
  read -r -p "Approve CS-001 render ${render_id} (sha256 ${sha:0:12}…) as ${OPERATOR_LOGIN}? [y/N] " answer
  [[ "$answer" == "y" ]] || { echo "not approved; stopping"; exit 1; }
fi
cli approve CS-001 --render "$render_id" --sha256 "$sha"

echo "== waiting for publish, reporting and memory"
deadline=$((SECONDS + TIMEOUT))   # time spent at the approval prompt doesn't count
until cli trace show CS-001 >/tmp/comic-spy-trace.txt 2>&1; do
  if (( SECONDS > deadline )); then cat /tmp/comic-spy-trace.txt; cli jobs list --episode CS-001; exit 1; fi
  sleep 5
done
cat /tmp/comic-spy-trace.txt
echo
cli health

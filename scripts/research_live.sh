#!/usr/bin/env bash
# Run live research (Agent 1) for one episode and print the brief.
#
#   scripts/research_live.sh CS-001 --fresh      (reads OPERATOR_LOGIN/OPERATOR_PASSWORD and keys from .env)
#
# Uses the real Claude and Firecrawl keys from .env. The episode is marked LIVE, so it never mixes
# with fixture data. --fresh deletes the local stack's data first (the fixture trace marks CS-001 as
# started, so Short 001 needs a clean stack); you'll be asked to confirm unless you add --yes.
# --retry keeps all data: rebuilds the workers with the latest code and re-runs the episode's
# blocked research job (use it after fixing a key, a credit top-up or a code update).
# --rerun keeps all data too, but researches the episode again from scratch from the approved
# sites; the previous brief stays in its history.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ -f .env ]] || { echo ".env not found in $(pwd)"; exit 1; }
set -a; . ./.env; set +a    # keys and your login for Docker Compose; never printed

CODE=""; FRESH=false; YES=false; RETRY=false; RERUN=false
for arg in "$@"; do
  case "$arg" in --fresh) FRESH=true ;; --yes) YES=true ;; --retry) RETRY=true ;; --rerun) RERUN=true; RETRY=true ;;
    CS-*) CODE="$arg" ;;
    *) echo "unknown option $arg"; exit 2 ;; esac
done
: "${CODE:?usage: scripts/research_live.sh CS-001 [--fresh] [--yes] | CS-001 --retry | CS-001 --rerun}"
: "${OPERATOR_LOGIN:?set OPERATOR_LOGIN (your database login)}"
: "${OPERATOR_PASSWORD:?set OPERATOR_PASSWORD}"
TIMEOUT=${RESEARCH_TIMEOUT:-600}

for k in ANTHROPIC_API_KEY; do
  [[ -n "${!k:-}" ]] || { echo "$k is missing from .env"; exit 1; }
done

C=(docker compose -f infra/compose.yaml --profile tools)
ME="postgresql://${OPERATOR_LOGIN}:${OPERATOR_PASSWORD}@db:5432/comicspy"
cli() { "${C[@]}" run --rm -T -e DATABASE_URL="$ME" cli "$@"; }

if $RETRY; then
  echo "== rebuild workers with the latest code"
  "${C[@]}" build
  "${C[@]}" up -d scheduler worker render
  if $RERUN; then
    cli research rerun "$CODE"
  else
    job=$(cli jobs list --episode "$CODE" | awk '$3=="research" && $4=="blocked"{print $1}' | tail -1)
    [[ -n "$job" ]] || { echo "no blocked research job for $CODE"; cli jobs list --episode "$CODE"; exit 1; }
    cli jobs retry "$job"
  fi
fi

if ! $RETRY && $FRESH; then
  if ! $YES; then
    read -r -p "This deletes ALL local Comic Spy data (database and stored media, including the fixture trace). Continue? [y/N] " a
    [[ "$a" == "y" ]] || { echo "stopped; nothing deleted"; exit 1; }
  fi
  "${C[@]}" --profile publish down -v --remove-orphans
fi
mkdir -p vault/episodes vault/lessons && chmod -R a+rwX vault 2>/dev/null || true

if ! $RETRY; then
echo "== build images and start database + storage"
"${C[@]}" build
"${C[@]}" up -d --wait db storage
"${C[@]}" run --rm storage-init

echo "== migrate, your login, seed"
"${C[@]}" run --rm migrate
"${C[@]}" run --rm -T -e OPERATOR_PASSWORD="$OPERATOR_PASSWORD" cli \
  access add "$OPERATOR_LOGIN" --role operator --role editor --password-env OPERATOR_PASSWORD
cli seed

echo "== start ${CODE} live and the workers"
cli research start "$CODE"
"${C[@]}" up -d scheduler worker render
fi

echo "== researching (approved sites + Claude); this usually takes a minute or two"
deadline=$((SECONDS + TIMEOUT))
sleep 5
until status=$(cli jobs list --episode "$CODE" | awk '$3=="research"{print $4}' | tail -1) \
      && [[ "$status" == "blocked" || "$status" == "succeeded" || "$status" == "exhausted" ]]; do
  if (( SECONDS > deadline )); then echo "timed out"; cli jobs list --episode "$CODE"; exit 1; fi
  sleep 5
done
cli jobs list --episode "$CODE"
echo
cli research show "$CODE" || true

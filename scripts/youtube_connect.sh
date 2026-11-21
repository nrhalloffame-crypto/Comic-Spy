#!/usr/bin/env bash
# Connect your YouTube channel for private uploads (once). Nothing secret is printed or stored in the repo.
#
#   scripts/youtube_connect.sh
#
# Before running: in Google Cloud (project comic-spy-515317), YouTube Data API v3 enabled, the Google Auth
# Platform set up for an External app that is published ("In production"), and an OAuth client of type
# "Desktop app" whose JSON you downloaded (client_secret_....json, left in Downloads is fine).
set -euo pipefail
cd "$(dirname "$0")/.."
[[ -f .env ]] || { echo ".env not found in $(pwd)"; exit 1; }
set -a; . ./.env; set +a

SECRETS="$HOME/.comic-spy-secrets"
CLIENT="$SECRETS/youtube_client.json"
OUT="$SECRETS/youtube_oauth.json"
mkdir -p "$SECRETS"; chmod 700 "$SECRETS"
if [[ ! -s "$CLIENT" ]]; then
  shopt -s nullglob
  found=("$HOME"/Downloads/client_secret_*.json)
  if [[ ${#found[@]} -eq 1 ]]; then
    mv "${found[0]}" "$CLIENT"; chmod 600 "$CLIENT"
    echo "moved the OAuth client file from Downloads to $CLIENT"
  else
    echo "Put the OAuth client JSON (Desktop app) at $CLIENT, or leave exactly one client_secret_*.json in Downloads."
    exit 1
  fi
fi

C=(docker compose -f infra/compose.yaml --profile tools)
"${C[@]}" build cli >/dev/null
LOG="$(mktemp)"
"${C[@]}" run --rm -p 127.0.0.1:8765:8765 -v "$SECRETS:/secrets" cli \
  youtube connect --client /secrets/youtube_client.json --out /secrets/youtube_oauth.json | tee "$LOG"
CHANNEL="$(sed -n 's/^YOUTUBE_CHANNEL_ID=//p' "$LOG" | tr -d '\r' | tail -1)"
rm -f "$LOG"
[[ -n "$CHANNEL" && -s "$OUT" ]] || { echo "not connected"; exit 1; }
chmod 600 "$OUT"

# Record the channel and the credentials path in .env (replacing any earlier lines; nothing secret goes in).
grep -v -e '^YOUTUBE_CHANNEL_ID=' -e '^PUBLISHER_CREDENTIALS_FILE=' .env > .env.tmp && mv .env.tmp .env
printf 'YOUTUBE_CHANNEL_ID=%s\nPUBLISHER_CREDENTIALS_FILE=%s\n' "$CHANNEL" "$OUT" >> .env
chmod 600 .env
echo "saved YOUTUBE_CHANNEL_ID and PUBLISHER_CREDENTIALS_FILE in .env"

set -a; . ./.env; set +a
P=(docker compose -f infra/compose.yaml --profile publish)
"${P[@]}" up -d publisher
"${P[@]}" run --rm -T publisher youtube check

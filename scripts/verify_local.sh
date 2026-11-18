#!/usr/bin/env bash
# Implementation Guide §2.4: verify the build locally.
#   1. contract, config, storage and render tests;
#   2. PostgreSQL tests (migrations, slate import, SQL suites, the full trace under separate
#      logins) against a disposable `comicspy_test` database on the local stack;
#   3. render the five-panel fixture preview with FFmpeg into build/fixture/ and open it.
set -euo pipefail
cd "$(dirname "$0")/.."

C=(docker compose -f infra/compose.yaml --profile tools)
"${C[@]}" up -d --wait db
"${C[@]}" build test

echo "== tests (unit + PostgreSQL)"
"${C[@]}" run --rm -T test sh -c '
  set -e
  psql "$OWNER_URL" -tAc "SELECT 1 FROM pg_database WHERE datname = '"'"'comicspy_test'"'"'" | grep -q 1 \
    || psql "$OWNER_URL" -c "CREATE DATABASE comicspy_test"
  pytest -q
'

echo "== fixture preview"
mkdir -p build && chmod a+rwX build 2>/dev/null || true
"${C[@]}" run --rm -T test comic-spy render fixture --out build/fixture

preview=build/fixture/fixture_preview.mp4
test -s "$preview"
echo "preview: $preview"
if [[ "$(uname)" == "Darwin" && -z "${CI:-}" ]]; then
  open "$preview"   # opens in QuickTime Player
fi

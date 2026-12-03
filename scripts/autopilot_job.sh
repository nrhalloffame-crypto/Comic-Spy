#!/usr/bin/env bash
# Current autopilot step (run by scripts/autopilot.sh on the Mac). Changes with each step; history is in git.
# Step: list every Kristen voice sample in the database and rebuild the listening page (owner, 2026-12-03: "there were
# 8 voices"). No speech requests, no spending. → build/render3d/voices/ (voice_list.txt, index.html, audio)
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
C=(docker compose -f infra/compose.yaml --profile tools)
ME="postgresql://${OPERATOR_LOGIN}:${OPERATOR_PASSWORD}@db:5432/comicspy"
OUT=build/render3d/voices
mkdir -p "$OUT" && chmod a+rwX "$OUT"
"${C[@]}" run --rm -T -e DATABASE_URL="$ME" cli voice list > "$OUT/voice_list.txt" 2>&1 || true
cat "$OUT/voice_list.txt"
"${C[@]}" run --rm -T -e DATABASE_URL="$ME" -v "$PWD/$OUT:/app/$OUT" cli voice sheet --out "/app/$OUT" || true
ls -la "$OUT"

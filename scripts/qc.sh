#!/usr/bin/env bash
# QC a finished Short before posting (app/control/qc.py): length and format, loudness (-14 LUFS), brightness,
# caption band strip, and Gemini re-hearing the narration over the music and sound effects.
#
#   scripts/qc.sh build/render3d/cs003/cs003_final.mp4 --script build/render3d/cs003/narration.txt [--fix-loudness]
#   scripts/qc.sh build/render3d/cs003/cs003_final.mp4 --episode CS-003
#
# Runs in the render service (ffmpeg and the Vertex key). The narration check costs a few cents.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ $# -ge 1 ]] || { echo "usage: scripts/qc.sh VIDEO [--script TEXT | --episode CS-00X] [--fix-loudness]"; exit 1; }
[[ -f .env ]] || { echo ".env not found in $(pwd)"; exit 1; }
set -a; . ./.env; set +a
args=(); for a in "$@"; do
  if [[ -e "$a" ]]; then args+=("/app/$a"); else args+=("$a"); fi   # repo paths → container paths
done
C=(docker compose -f infra/compose.yaml --profile tools)
"${C[@]}" run --rm -T render qc "${args[@]}"

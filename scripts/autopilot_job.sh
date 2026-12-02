#!/usr/bin/env bash
# Current autopilot step (run by scripts/autopilot.sh on the Mac). Changes with each step; history is in git.
# Step: director's study of six Shorts the owner wants to learn from (2026-12-02) → build/render3d/direct/*.json
set -euo pipefail
cd "$(dirname "$0")/.."
scripts/director_study.sh \
  https://www.youtube.com/shorts/OiK7zYakjQQ \
  https://www.youtube.com/shorts/VgGtmFTAh_k \
  https://www.youtube.com/shorts/T52AmoEmiGs \
  https://www.youtube.com/shorts/h-bs8ZtbPX0 \
  https://www.youtube.com/shorts/EjugFqHl1eA \
  https://www.youtube.com/shorts/PY4Tuy3zlBE
ls -la build/render3d/direct

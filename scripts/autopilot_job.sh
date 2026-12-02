#!/usr/bin/env bash
# Current autopilot step (run by scripts/autopilot.sh on the Mac). Changes with each step; history is in git.
# Step: director's study of five more Shorts the owner wants to learn from (2026-12-02) → build/render3d/direct/*.json
set -euo pipefail
cd "$(dirname "$0")/.."
scripts/director_study.sh \
  https://www.youtube.com/shorts/iVaDuaWzgyw \
  https://www.youtube.com/shorts/mXaq8qzjO_4 \
  https://www.youtube.com/shorts/cQXAVby00pQ \
  https://www.youtube.com/shorts/WqYElqM3RRw \
  https://www.youtube.com/shorts/ia7T1BPO9-E
ls -la build/render3d/direct

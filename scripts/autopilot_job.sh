#!/usr/bin/env bash
# Current autopilot step (run by scripts/autopilot.sh on the Mac). Changes with each step; history is in git.
# Step: CS-006 (Top 5 Batman Movie Entrances) suit test: one drawing of Batman in his suit, named plainly (~$0.07).
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
mkdir -p build/poses && chmod a+rwX build/poses
scripts/poses.sh assets/poses/CS-006/E12.yaml || echo "SUIT TEST: refused"
mkdir -p build/render3d/cs006 && cp build/poses/CS-006/E12_suittest/k0.png build/render3d/cs006/suit_test.png 2>/dev/null || true
ls -la build/render3d/cs006

#!/usr/bin/env bash
# Current autopilot step (run by scripts/autopilot.sh on the Mac). Changes with each step; history is in git.
# Step: CS-002 practice with 3D blocking (owner, 2026-12-03), part 1 of 2: render the 3D blocking stills for P1, P2,
# P4 and P5 (CPU only, no image-model cost) and their contact sheets, for review before anything is drawn.
# → build/render3d/blocking/CS-002/P*/contact.png, copied to build/render3d/cs002_3d/
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
for i in $(seq 1 540); do docker info >/dev/null 2>&1 && break; [[ $i == 1 ]] && echo "waiting for Docker…"; sleep 20; done
docker builder prune -af >/dev/null || true
docker image prune -f >/dev/null || true
C=(docker compose -f infra/compose.yaml --profile tools)
R=(docker compose -f infra/compose.yaml --profile render3d)
"${C[@]}" build
"${R[@]}" build render3d
"${C[@]}" run --rm -T migrate
OUT=build/render3d/cs002_3d
mkdir -p "$OUT" build/render3d/blocking && chmod a+rwX "$OUT" build/render3d/blocking

failed=()
for p in P2 P1 P4 P5; do
  echo "== blocking $p"
  start=$(date +%s)
  if scripts/blocking.sh "assets/poses/CS-002_${p}_3d.yaml" "assets/poses/stage/CS-002_$p.json"; then
    cp "build/render3d/blocking/CS-002/$p/contact.png" "$OUT/blocking_$p.png"
    echo "   $(( $(date +%s) - start ))s"
  else
    failed+=("$p")
  fi
done
ls -la "$OUT"
if (( ${#failed[@]} )); then echo "blocking failed for: ${failed[*]}"; exit 1; fi

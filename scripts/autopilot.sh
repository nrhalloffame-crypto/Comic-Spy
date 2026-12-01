#!/usr/bin/env bash
# Autopilot (owner's request, 2026-12-01): start once, leave running. Claude pushes work to the `autopilot`
# branch; every new commit is pulled (fast-forward only), images whose files changed are rebuilt, and the step's
# job (scripts/autopilot_job.sh) runs. Output, logs and status go to build/render3d/ for Claude to review.
#
#   git fetch && git checkout autopilot && scripts/autopilot.sh
#
# Limits: it only follows the `autopilot` branch of this repo; it never pushes; the job script is reviewed in the
# repo like any other code and runs the offline render3d/blender containers (no keys, no network). It never
# approves, uploads or spends anything: those stay your clicks in the station. Ctrl-C stops it.
set -uo pipefail
cd "$(dirname "$0")/.."

BRANCH=autopilot
OUT=build/render3d
mkdir -p "$OUT"
export CI=1

[[ "$(git rev-parse --abbrev-ref HEAD)" == "$BRANCH" ]] || { echo "run: git checkout $BRANCH"; exit 1; }

status() { printf '{"commit":"%s","exit":%s,"step":"%s","at":"%s"}\n' "$1" "$2" "$3" \
  "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$OUT/autopilot_status.json"; }

changed() { [[ -z "$1" ]] || ! git diff --quiet "$1" HEAD -- "${@:2}"; }

run_once() {
  local before="$1" head code=0
  head="$(git rev-parse HEAD)"
  echo "== $(date '+%H:%M:%S') ${head:0:7}: $(git log -1 --format=%s)"
  status "$head" null running
  {
    if changed "$before" infra/Dockerfile.blender; then scripts/cast3d.sh build || exit 10; fi
    if changed "$before" render3d infra/Dockerfile.render3d; then scripts/render3d.sh build || exit 11; fi
    docker image prune -f >/dev/null || true  # drop the replaced image layers so Docker's disk doesn't fill up
    bash scripts/autopilot_job.sh
  } > "$OUT/autopilot.log" 2>&1 || code=$?
  status "$head" "$code" done
  [[ $code -eq 0 ]] && echo "   done" || echo "   failed (exit $code) — Claude reads the log and pushes a fix"
}

echo "Autopilot: following origin/$BRANCH. Leave this window open; Ctrl-C to stop."
run_once ""
while true; do
  sleep 20
  git fetch -q origin "$BRANCH" 2>/dev/null || continue
  local_head="$(git rev-parse HEAD)"
  if [[ "$local_head" != "$(git rev-parse "origin/$BRANCH")" ]]; then
    git merge --ff-only -q "origin/$BRANCH" || { echo "cannot fast-forward; stopping"; status "$local_head" 20 blocked; exit 20; }
    run_once "$local_head"
  fi
done

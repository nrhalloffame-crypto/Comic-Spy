#!/usr/bin/env bash
# Hands-off loop for 3D cast work (docs/3D_PIPELINE.md). Start it once in Terminal and leave it running:
#
#   scripts/cast3d_watch.sh
#
# Every 30 s it checks this branch on GitHub. When there is a new commit it pulls it (fast-forward only),
# rebuilds the Blender / render3d images only if their files changed, runs `scripts/cast3d.sh all`, and writes
# the log, turnaround pictures and a status file into build/render3d/, where Claude can read them.
# It runs once at start, never pushes anything, never touches .env or secrets. Stop it with Ctrl-C.
set -uo pipefail
cd "$(dirname "$0")/.."

OUT=build/render3d
mkdir -p "$OUT"
export CI=1   # don't pop open every picture on each run
branch="$(git rev-parse --abbrev-ref HEAD)"

status() {  # commit exit_code step
  printf '{"commit":"%s","exit":%s,"step":"%s","at":"%s"}\n' "$1" "$2" "$3" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
    > "$OUT/watch_status.json"
}

run_once() {
  local before="$1" after code=0
  after="$(git rev-parse HEAD)"
  echo "== $(date '+%H:%M:%S') running ${after:0:7}"
  status "$after" null running
  {
    if [[ -n "$before" ]] && git diff --quiet "$before" "$after" -- infra/Dockerfile.blender; then :; else
      echo "-- rebuilding Blender image"; scripts/cast3d.sh build || exit 10
    fi
    if [[ -n "$before" ]] && git diff --quiet "$before" "$after" -- render3d infra/Dockerfile.render3d; then :; else
      echo "-- rebuilding render3d image"; scripts/render3d.sh build || exit 11
    fi
    scripts/cast3d.sh all
  } > "$OUT/watch.log" 2>&1 || code=$?
  status "$after" "$code" done
  if [[ $code -eq 0 ]]; then echo "   done: turnarounds in $OUT"; else echo "   failed (exit $code): see $OUT/watch.log"; fi
}

echo "Watching origin/$branch. Leave this window open; Ctrl-C to stop."
run_once ""
while true; do
  sleep 30
  git fetch -q origin "$branch" 2>/dev/null || continue
  local_head="$(git rev-parse HEAD)"
  remote_head="$(git rev-parse "origin/$branch")"
  if [[ "$local_head" != "$remote_head" ]]; then
    if git merge --ff-only -q "origin/$branch"; then
      run_once "$local_head"
    else
      echo "cannot fast-forward (local changes?); stopping"; status "$local_head" 20 blocked; exit 20
    fi
  fi
done

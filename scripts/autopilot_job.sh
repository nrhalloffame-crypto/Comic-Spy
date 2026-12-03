#!/usr/bin/env bash
# Current autopilot step (run by scripts/autopilot.sh on the Mac). Changes with each step; history is in git.
# Step: retention research (owner, 2026-12-03: retention under 45%). Runs the youtube-video-skills research script
# (tools/yt_research.py, no API key) for a handful of searches in our niche, spaced out so YouTube doesn't block it.
# Output: build/render3d/research/*.json and *.txt. No spending, no drawing.
set -euo pipefail
cd "$(dirname "$0")/.."
OUT=build/render3d/research
mkdir -p "$OUT"
run() {  # name, args...
  local name=$1; shift
  echo "== $name: $*"
  python3 tools/yt_research.py "$@" --json "$OUT/$name.json" > "$OUT/$name.txt" 2>&1 || echo "failed: $name"
  cat "$OUT/$name.txt" | tail -25
  sleep 25
}
run spiderman_month_outliers "spider-man" --kind shorts --when month --outliers 6
run top5_spiderman_popular "top 5 spider-man" --kind shorts --when all --popular
run ranking_marvel_outliers "marvel ranked" --kind shorts --when month --outliers 6
run comic_facts_outliers "comic book facts" --kind shorts --when month --outliers 6
run title_cs005 "spider-man movie rescues" --kind shorts --when all --title "Top 5 Spider-Man Movie Rescues (Ranked by Risk)"
ls -la "$OUT"

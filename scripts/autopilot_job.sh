#!/usr/bin/env bash
# Current autopilot step (run by scripts/autopilot.sh on the Mac). Changes with each step; history is in git.
# Step: male voice samples (owner, 2026-12-03: "I need a man's voice"). Six of Gemini's male voices read CS-006's real
# lines (~1.5 cents each), then each is sped up to 1.5x as it would play in a Short.
# → build/render3d/voices_male/<voice>_1.5x.mp3
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
C=(docker compose -f infra/compose.yaml --profile tools)
F=(docker run --rm -v "$PWD:/w" -w /w --entrypoint ffmpeg comic-spy-render:local -v error -y)
ME="postgresql://${OPERATOR_LOGIN}:${OPERATOR_PASSWORD}@db:5432/comicspy"
"${C[@]}" build
"${C[@]}" up -d worker render
TEXT="Batman's scariest entrance froze a whole gang. Five. He drives through the wall. Hockey pads, not invited. Four. The cops look up. He's on the ceiling. Three. He dangles a mugger off a roof: I'm Batman. Two. Falcone's men vanish into the dark, one by one. One. He steps out of the shadows: I'm vengeance."   # CS-006 lines (the Mac has no PyYAML outside Docker)
echo "script: $TEXT"
"${C[@]}" run --rm -T render voice samples --as "$OPERATOR_LOGIN" --text "$TEXT" \
  --voice Puck --voice Fenrir --voice Sadachbia --voice Charon --voice Algenib --voice Orus
OUT=build/render3d/voices_male
mkdir -p build/voices_all "$OUT" && chmod a+rwX build/voices_all "$OUT"
"${C[@]}" run --rm -T -e DATABASE_URL="$ME" -v "$PWD/build/voices_all:/app/build/voices_all" cli voice sheet --out /app/build/voices_all
"${C[@]}" run --rm -T -e DATABASE_URL="$ME" cli voice list | grep -E "Puck|Fenrir|Sadachbia|Charon|Algenib|Orus|voice:" || true
for v in puck fenrir sadachbia charon algenib orus; do
  f=$(ls -t build/voices_all/$v-*.wav 2>/dev/null | head -1) || true
  [[ -n "$f" ]] && "${F[@]}" -i "$f" -filter:a "atempo=1.5" -b:a 128k "$OUT/${v}_1.5x.mp3"
done
ls -la "$OUT"

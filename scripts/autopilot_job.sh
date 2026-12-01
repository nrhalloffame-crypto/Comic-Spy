#!/usr/bin/env bash
# Current autopilot step (run by scripts/autopilot.sh on the Mac). Changes with each step; history is in git.
# Step: gather CS-002 references for the full 3D Short: approved panel images, the approved animatic (narration
# audio + panel timing), from the local station (localhost only) → build/render3d/cs002/.
set -euo pipefail
cd "$(dirname "$0")/.."
OUT=build/render3d/cs002
mkdir -p "$OUT" && chmod a+rwX "$OUT"
S=http://localhost:8800
for i in 17 18 19 20 21; do
  curl -sf "$S/media/image/$i" -o "$OUT/panel_$i.png" && echo "panel image $i: $(wc -c < "$OUT/panel_$i.png") bytes"
done
curl -sf "$S/media/render/4" -o "$OUT/animatic.mp4" && echo "animatic: $(wc -c < "$OUT/animatic.mp4") bytes"
for s in peter_parker flash_thompson; do
  echo "card picture $s: HTTP $(curl -s -o /dev/null -w '%{http_code}' "$S/media/cast3d/$s")"
done
F=(docker run --rm -v "$PWD/$OUT:/w" --entrypoint ffmpeg comic-spy-render:local)
P=(docker run --rm -v "$PWD/$OUT:/w" --entrypoint ffprobe comic-spy-render:local)
"${P[@]}" -v error -show_entries stream=codec_type,codec_name,width,height,r_frame_rate,sample_rate,channels:format=duration -of json /w/animatic.mp4 > "$OUT/animatic_probe.json"
"${F[@]}" -v error -y -i /w/animatic.mp4 -vn -ac 1 -ar 48000 /w/narration.wav
"${F[@]}" -hide_banner -i /w/animatic.mp4 -vf "select='gt(scene,0.25)',showinfo" -an -f null - 2> "$OUT/cuts.log" || true
grep -o "pts_time:[0-9.]*" "$OUT/cuts.log" | cut -d: -f2 > "$OUT/cuts.txt" || true
"${F[@]}" -hide_banner -i /w/narration.wav -af silencedetect=noise=-38dB:d=0.25 -f null - 2> "$OUT/silence.log" || true
"${F[@]}" -v error -y -i /w/animatic.mp4 -vf "fps=1,scale=180:-1,tile=11x4" -frames:v 1 /w/animatic_sheet.png
echo "cuts at: $(tr '\n' ' ' < "$OUT/cuts.txt")"
ls -la "$OUT"

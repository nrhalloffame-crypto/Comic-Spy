#!/usr/bin/env bash
# Current autopilot step (run by scripts/autopilot.sh on the Mac). Changes with each step; history is in git.
# Step: Kristen's new look in 3D (turnaround for approval) + CS-002 full 3D Short (P1–P5, 43.5 s) with narration, SFX, captions and overlays → build/render3d/cs002/
set -euo pipefail
cd "$(dirname "$0")/.."
R=(docker compose -f infra/compose.yaml --profile render3d)
OUT=build/render3d/cs002
EP=assets3d/episodes/CS-002
mkdir -p "$OUT" "$EP" && chmod a+rwX "$OUT"

# 1. Kristen (new look, cast.yaml narrator:) and background students; Peter and Flash rebuild to the same files.
start=$(date +%s)
scripts/cast3d.sh make
echo "cast: $(( $(date +%s) - start ))s"
ls -la assets3d/cast
scripts/cast3d.sh turnaround kristen

# 2. Episode media: approved narration, Kristen's approved artwork, synthesized SFX.
cp "$OUT/narration.wav" "$EP/narration.wav"
# Kristen's new look (owner, 2026-12-01) as insets until her 3D model is approved.
cp assets/kristen/v2/explain.png "$EP/kristen_portrait.png"
cp assets/kristen/v2/comic.png "$EP/kristen_glasses.png"
F=(docker run --rm -v "$PWD/$EP:/w" --entrypoint ffmpeg comic-spy-render:local -v error -y)
"${F[@]}" -f lavfi -i "anoisesrc=d=0.5:c=pink:a=0.8:r=48000" \
  -af "highpass=f=500,lowpass=f=4500,afade=t=in:d=0.2,afade=t=out:st=0.22:d=0.28" -ac 1 /w/sfx_whoosh.wav
"${F[@]}" -f lavfi -i "aevalsrc='0.9*sin(2*PI*(55+140*exp(-t*25))*t)*exp(-t*8)':d=0.6:s=48000" \
  -f lavfi -i "anoisesrc=d=0.08:c=white:a=0.6:r=48000" \
  -filter_complex "[1]lowpass=f=2500,afade=t=out:d=0.08[n];[0][n]amix=inputs=2:normalize=0" -ac 1 /w/sfx_impact.wav
"${F[@]}" -f lavfi -i "aevalsrc='0.9*sin(2*PI*48*t)*exp(-t*11)':d=0.5:s=48000" -ac 1 /w/sfx_thud.wav
"${F[@]}" -f lavfi -i "anoisesrc=d=2.6:c=pink:a=0.7:r=48000" \
  -af "bandpass=f=1100:width_type=h:w=1600,tremolo=f=6:d=0.45,afade=t=in:d=0.3,afade=t=out:st=1.9:d=0.7" -ac 1 /w/sfx_cheer.wav
ls -la "$EP"

# 3. Render the Short.
start=$(date +%s)
"${R[@]}" run --rm -T render3d render src/index.ts CS002 out/cs002/cs002_3d.mp4 --log=error
echo "render: $(( $(date +%s) - start ))s"

# 4. Review material: contact sheet (every 45 frames = 1.5 s) and audio check.
docker run --rm -v "$PWD/$OUT:/w" --entrypoint ffmpeg comic-spy-render:local -v error -y -i /w/cs002_3d.mp4 \
  -vf "select='not(mod(n\,45))',scale=216:-1,drawtext=text='%{n}':x=6:y=6:fontsize=20:fontcolor=white:box=1:boxcolor=black@0.6,tile=10x3" \
  -frames:v 1 /w/cs002_contact.png
docker run --rm -v "$PWD/$OUT:/w" --entrypoint ffprobe comic-spy-render:local -v error \
  -show_entries stream=codec_type,codec_name,width,height,r_frame_rate,sample_rate:format=duration -of json /w/cs002_3d.mp4
docker run --rm -v "$PWD/$OUT:/w" --entrypoint ffmpeg comic-spy-render:local -hide_banner -i /w/cs002_3d.mp4 \
  -af volumedetect -vn -f null - 2>&1 | grep -E "mean_volume|max_volume" || true
ls -la "$OUT"

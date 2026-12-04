#!/usr/bin/env bash
# 3D blocking stills (docs/STOP_MOTION.md · "3D blocking"): render a pose sequence's scene, set up in 3D with the cast
# models (assets/poses/stage/<CODE>_<PANEL>.json), at the time of every frame the image model will draw. The pose
# file's `blocking:` folder receives k0.png, t0_1.png, ... plus contact.png, a labelled sheet to review before drawing.
#
#   scripts/blocking.sh assets/poses/CS-002_P2_3d.yaml assets/poses/stage/CS-002_P2.json
#
# No image-model cost: everything renders on this Mac's CPU.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ $# -eq 2 ]] || { echo "usage: scripts/blocking.sh <pose file> <stage file>"; exit 1; }
SEQ="$1"; STAGE="$2"
[[ -f .env ]] && { set -a; . ./.env; set +a; }
T=(docker compose -f infra/compose.yaml --profile tools)
R=(docker compose -f infra/compose.yaml --profile render3d)
F=(docker run --rm -v "$PWD:/w" -w /w --entrypoint ffmpeg comic-spy-render:local -v error -y)

dir=$(sed -n 's/^blocking: *//p' "$SEQ")
[[ "$dir" == build/render3d/blocking/* ]] || { echo "$SEQ: blocking: must be under build/render3d/blocking/"; exit 1; }
sub=${dir#build/render3d/}
mkdir -p "$dir" && chmod a+rwX "$dir" && rm -f "$dir"/*.png

plan=$("${T[@]}" run --rm -T -v "$PWD/assets/poses:/app/assets/poses:ro" render poses plan "/app/$SEQ")
printf '%s\n' "$plan" > "$dir/plan.txt"
python3 - "$STAGE" "$dir/plan.txt" "$dir/props.json" <<'PY'
import json, sys
stage = json.load(open(sys.argv[1]))
times = [float(line.split()[1]) for line in open(sys.argv[2]) if line.strip()]
json.dump({"stage": stage, "times": times}, open(sys.argv[3], "w"))
PY

"${R[@]}" run --rm -T render3d render src/index.ts Blocking "out/$sub/frames" --sequence --image-format=png \
  --props="out/$sub/props.json" --log=error
i=0
while read -r id at; do
  src=$(ls "$dir/frames/" | sort | sed -n "$((i + 1))p")
  mv "$dir/frames/$src" "$dir/$id.png"
  i=$((i + 1))
done < "$dir/plan.txt"
rmdir "$dir/frames" 2>/dev/null || true

# Contact sheet in time order, each still labelled with its frame id.
order=$(sort -k2 -n "$dir/plan.txt" | awk '{print $1}')
args=(); n=0
for id in $order; do args+=(-i "$dir/$id.png"); n=$((n + 1)); done
filter=""; k=0
for id in $order; do
  filter+="[$k:v]scale=216:-1,drawtext=text='$id':x=6:y=6:fontsize=22:fontcolor=white:box=1:boxcolor=black@0.6[v$k];"
  k=$((k + 1))
done
cols=$(( n < 9 ? n : 9 )); rows=$(( (n + cols - 1) / cols ))
for ((k = 0; k < n; k++)); do filter+="[v$k]"; done
layout=$(python3 -c "print('|'.join(f'{(i%$cols)*216}_{(i//$cols)*384}' for i in range($n)))")
filter+="xstack=inputs=$n:layout=$layout:fill=black"
"${F[@]}" "${args[@]}" -filter_complex "$filter" -frames:v 1 "$dir/contact.png"
echo "blocking: $n stills in $dir (contact.png)"

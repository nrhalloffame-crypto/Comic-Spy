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
mkdir -p "$dir" && chmod a+rwX "$dir" && rm -rf "$dir"/*.png "$dir/frames"

plan=$("${T[@]}" run --rm -T -v "$PWD/assets/poses:/app/assets/poses:ro" render poses plan "/app/$SEQ")
printf '%s\n' "$plan" > "$dir/plan.txt"
python3 - "$STAGE" "$dir/plan.txt" "$dir/props.json" <<'PY'
import json, sys
stage = json.load(open(sys.argv[1]))
times = [float(line.split()[1]) for line in open(sys.argv[2]) if line.strip()]
json.dump({"stage": stage, "times": times}, open(sys.argv[3], "w"))
PY

count=$(wc -l < "$dir/plan.txt" | tr -d ' ')
"${R[@]}" run --rm -T render3d render src/index.ts Blocking "out/$sub/frames" --sequence --image-format=png \
  --frames="0-$((count - 1))" --props="out/$sub/props.json" --log=error
# Frame N shows the plan's Nth time; files are element-NN.png (sometimes in subfolders), so match by number.
python3 - "$dir" <<'PY'
import os, re, sys
d = sys.argv[1]
ids = [line.split()[0] for line in open(os.path.join(d, "plan.txt")) if line.strip()]
found = {}
for root, _, files in os.walk(os.path.join(d, "frames")):
    for f in files:
        m = re.match(r"element-0*(\d+)\.png$", f)
        if m:
            found[int(m.group(1))] = os.path.join(root, f)
missing = [i for i in range(len(ids)) if i not in found]
if missing:
    sys.exit(f"blocking: frames {missing} were not rendered")
for i, fid in enumerate(ids):
    os.replace(found[i], os.path.join(d, fid + ".png"))
PY
rm -rf "$dir/frames"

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

#!/usr/bin/env bash
# Current autopilot step (run by scripts/autopilot.sh on the Mac). Changes with each step; history is in git.
# Step: cartoon faces built in code (owner chose fully 3D faces, 2026-12-04). Rebuild Peter, Flash and Kristen with
# blender/face_kit.py (sculpted head, big eyes with lids, brows, talking mouth), then render a face test: each
# character's expressions plus Kristen's talking mouth shapes, for review before any episode uses them.
# → build/render3d/facetest/facetest.png (labelled sheet) and one still per cell
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
for i in $(seq 1 540); do docker info >/dev/null 2>&1 && break; [[ $i == 1 ]] && echo "waiting for Docker…"; sleep 20; done
docker builder prune -af >/dev/null || true
docker image prune -f >/dev/null || true
R=(docker compose -f infra/compose.yaml --profile render3d)
F=(docker run --rm -v "$PWD:/w" -w /w --entrypoint ffmpeg comic-spy-render:local -v error -y)
OUT=build/render3d/facetest
mkdir -p "$OUT" assets3d/cast/pre_face && chmod a+rwX "$OUT"

# keep the faceless models once, so nothing is lost if the faces need another round
for s in peter_parker flash_thompson kristen; do
  [[ -f assets3d/cast/pre_face/$s.glb ]] || cp "assets3d/cast/$s.glb" assets3d/cast/pre_face/ 2>/dev/null || true
done
scripts/cast3d.sh build
for s in peter_parker flash_thompson kristen; do scripts/cast3d.sh make "$s"; done
grep -E "^\[cast3d\]" build/render3d/cast3d.log | tail -5 || true
"${R[@]}" build render3d

python3 - "$OUT" <<'PY'
import json, sys
out = sys.argv[1]
cells, labels = [], []
for who in ("peter", "flash", "kristen"):
    for expr, angle in (("neutral", 0), ("neutral", 35), ("happy", 0), ("grin", 0), ("angry", 0), ("sad", 0),
                        ("shocked", 0), ("smug", 0), ("closed", 0)):
        cells.append({"who": who, "expr": expr, "angle": angle})
        labels.append(f"{who} {expr}{' turned' if angle else ''}")
for v in "ABCDEFGH":
    cells.append({"who": "kristen", "viseme": v})
    labels.append(f"kristen mouth {v}")
json.dump({"cells": cells}, open(f"{out}/props.json", "w"))
open(f"{out}/labels.txt", "w").write("\n".join(labels) + "\n")
PY
n=$(wc -l < "$OUT/labels.txt" | tr -d ' ')
rm -rf "$OUT/frames"
"${R[@]}" run --rm -T render3d render src/index.ts FaceTest out/facetest/frames --sequence --image-format=png \
  --frames="0-$((n - 1))" --props=out/facetest/props.json --log=error
python3 - "$OUT" <<'PY'
import os, re, sys
d = sys.argv[1]
labels = [l.strip() for l in open(os.path.join(d, "labels.txt")) if l.strip()]
found = {}
for root, _, files in os.walk(os.path.join(d, "frames")):
    for f in files:
        m = re.match(r"element-0*(\d+)\.png$", f)
        if m:
            found[int(m.group(1))] = os.path.join(root, f)
for i, lab in enumerate(labels):
    os.replace(found[i], os.path.join(d, f"{i:02d}_" + lab.replace(" ", "_").replace("/", "") + ".png"))
PY
rm -rf "$OUT/frames"
# labelled sheet: 9 columns (each character's row of expressions; Kristen's mouth shapes on the last row)
args=(); filter=""; k=0
for f in $(ls "$OUT"/[0-9][0-9]_*.png | sort); do
  lab=$(basename "$f" .png | cut -d_ -f2- | tr '_' ' ')
  args+=(-i "$f")
  filter+="[$k:v]scale=300:300,drawtext=text='$lab':x=6:y=270:fontsize=20:fontcolor=white:box=1:boxcolor=black@0.6[v$k];"
  k=$((k + 1))
done
layout=$(python3 -c "print('|'.join(f'{(i%9)*300}_{(i//9)*300}' for i in range($k)))")
for ((i = 0; i < k; i++)); do filter+="[v$i]"; done
filter+="xstack=inputs=$k:layout=$layout:fill=white"
"${F[@]}" "${args[@]}" -filter_complex "$filter" -frames:v 1 "$OUT/facetest.png"
ls -la "$OUT" | tail -5

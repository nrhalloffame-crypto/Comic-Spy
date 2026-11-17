#!/usr/bin/env bash
# Section 1.3: trace the synthetic CS-001 fixture end to end on the local stack.
# Prerequisites: `docker compose -f infra/compose.yaml up -d`, a venv with `pip install -e ".[dev]"`,
# and .env loaded (APP_ENV=local so fixture providers are used). Use a fresh database: the
# fixture marks CS-001 as started.
set -euo pipefail

: "${OPERATOR_IDENTITY:?set OPERATOR_IDENTITY (you are operator and editor)}"

comic-spy db migrate
comic-spy slate import
comic-spy trace start CS-001

echo "== production stages (research -> final review)"
comic-spy worker run --until-idle

echo "== waiting for the editor's approval"
line=$(comic-spy pending | grep '^CS-001' | head -1)
render_id=$(awk '{print $3}' <<<"$line")
sha=$(awk '{print $5}' <<<"$line")
comic-spy pending
read -r -p "Approve CS-001 render ${render_id} (sha256 ${sha:0:12}…) as ${OPERATOR_IDENTITY}? [y/N] " answer
[[ "$answer" == "y" ]] || { echo "not approved; stopping"; exit 1; }
comic-spy approve CS-001 --render "$render_id" --sha256 "$sha"

echo "== isolated publisher (simulated private upload)"
comic-spy worker run --publisher --until-idle

echo "== reporting and memory"
comic-spy worker run --until-idle

comic-spy trace show CS-001

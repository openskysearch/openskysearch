#!/usr/bin/env bash
# Put the public files and a fresh scoreboard in one folder.
set -euo pipefail
out=$1; mkdir -p "$out/tasks"
cp index.html og.png CNAME AGENTS.md "$out/"
cp -r tasks/open "$out/tasks/open"
# A visitor may be halfway through a batch that someone else just finished.
if [ -d tasks/done ]; then cp -n tasks/done/*.json "$out/tasks/open/" || true; fi
if [ -n "${CONTROLS_B64:-}" ]; then
  k=$(mktemp); trap 'rm -f "$k"' EXIT
  printf %s "$CONTROLS_B64" | base64 -d | gunzip > "$k"
  python3 tools/score.py --root . --controls "$k" --out "$out/scoreboard.json"
  python3 tools/card.py "$out/scoreboard.json" "$out/card.svg"
else
  echo "::warning::The secret CONTROLS_B64 is not set, so there is no scoreboard yet."
fi

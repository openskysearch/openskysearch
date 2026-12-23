#!/usr/bin/env bash
# Commit the given folders to main as the GitHub Actions bot. Tries again if someone else pushed first.
set -euo pipefail
msg=$1; shift
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
for d in "$@"; do if [ -d "$d" ]; then git add -- "$d"; fi; done
if git diff --cached --quiet; then echo "nothing to add"; exit 0; fi
git commit -q -m "$msg"
for i in 1 2 3 4 5; do
  if git push -q origin HEAD:main; then exit 0; fi
  sleep $((i * 2)); git pull -q --rebase origin main
done
exit 1

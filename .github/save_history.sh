#!/bin/bash
# Commits history.csv after a fog check. Fetches the newest version first, because another run
# or a merged change may have arrived in the meantime. If both runs changed the same line, this one wins.
[ -f history.csv ] || exit 0
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git add history.csv
git diff --cached --quiet || git commit -m "Fog history $(date +%F)"
for pause in 0 5 20; do
  sleep $pause
  git pull --rebase -X theirs && git push && exit 0
done
exit 1

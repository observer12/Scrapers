#!/usr/bin/env bash
#   cron:  0 3 * * *  bash $HOME/pcgraph/scripts/run_home.sh
set -u
export GIT_AUTHOR_NAME="price-bot" GIT_COMMITTER_NAME="price-bot"
export GIT_AUTHOR_EMAIL="41898282+github-actions[bot]@users.noreply.github.com"
export GIT_COMMITTER_EMAIL="$GIT_AUTHOR_EMAIL"
REPO="${PCGRAPH_REPO:-$HOME/pcgraph}"
PY="${PCGRAPH_PY:-$HOME/pcgraph-venv/bin/python}"
LOGDIR="$HOME/pcgraph-logs"
mkdir -p "$LOGDIR"
exec >>"$LOGDIR/$(date -u +%Y-%m).log" 2>&1
echo "=== $(date -u '+%Y-%m-%d %H:%M') UTC"

exec 9>"$HOME/.pcgraph.lock"
if command -v flock >/dev/null && ! flock -n 9; then
  echo "another run is still going; skipped"
  exit 0
fi

cd "$REPO" || { echo "no repository at $REPO"; exit 1; }
git fetch -q origin main && git reset -q --hard origin/main || { echo "could not reach GitHub"; exit 1; }

args=(--runner home "$@")
(cd scraper && "$PY" -m pcgraph.run "${args[@]}") || { echo "collection failed; skipping publication"; exit 1; }

for arg in "${args[@]}"; do
  [[ "$arg" == "--dry-run" ]] && exit 0
done

git add data
if git diff --cached --quiet; then
  echo "no price changes"
  exit 0
fi
git -c user.name="price-bot" -c user.email="41898282+github-actions[bot]@users.noreply.github.com" \
  commit -q -m "Home-runner prices $(TZ=Asia/Dhaka date '+%Y-%m-%d %H:%M')"
for i in 1 2 3; do
  if git pull -q --rebase origin main && git push -q origin HEAD:main; then
    echo "saved to GitHub"
    exit 0
  fi
  git rebase --abort 2>/dev/null
  sleep 15
done
echo "could not save to GitHub (tried 3 times)"
exit 1

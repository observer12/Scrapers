#!/usr/bin/env bash
# Legacy hand-over: commit the collected prices in the pc-graph checkout and push them to main.
#
#   cd pc-graph && bash ../scripts/legacy_push.sh <remote-url> <commit-message>
#
# Runs inside the pc-graph checkout (shallow, sparse to data/) after the new data/ has been copied in.
#
# Other work lands on pc-graph main while a run collects (about 30 minutes), and a plain push is then
# refused. On 2 Dec 2026 that lost the day's prices although the commits that landed never touched data/.
# So when the push is refused this fetches the new main and, ONLY if its data/ tree is still exactly the
# baseline the run started from, puts the same data/ on top of it and pushes again. If data/ changed
# underneath the run it stops: the collected prices were computed from an older baseline and must not
# be replayed over newer ones. The guarded backup schedule later that Dhaka day is the recovery.
set -euo pipefail

remote="${1:?remote url}"
message="${2:?commit message}"
attempts="${LEGACY_PUSH_ATTEMPTS:-3}"

export GIT_AUTHOR_NAME=price-bot GIT_COMMITTER_NAME=price-bot
export GIT_AUTHOR_EMAIL=41898282+github-actions[bot]@users.noreply.github.com
export GIT_COMMITTER_EMAIL="$GIT_AUTHOR_EMAIL"

git add -- data
if git diff --cached --quiet; then
  echo "No price changes to publish."
  exit 0
fi
git commit -q -m "$message"

ours="$(git rev-parse HEAD)"
our_data="$(git rev-parse "$ours:data")"
base_data="$(git rev-parse "$ours^:data")"

for ((i = 1; ; i++)); do
  if git push --quiet "$remote" "$ours:refs/heads/main"; then
    echo "Published prices (attempt $i)."
    exit 0
  fi
  if ((i >= attempts)); then
    echo "::error::Push to main refused $i times; prices not published."
    exit 1
  fi
  # The checkout is blob-less and its promisor remote ("origin") has no credentials, so fetching from
  # the URL directly made git download missing objects from origin and fail ("could not read Username",
  # 3 Dec 2026). Fetch through origin, pointed at the authenticated URL for this step only, and blob-less.
  if [[ -z "${origin_url+set}" ]]; then
    origin_url="$(git remote get-url origin)"
    trap 'git remote set-url origin "$origin_url"' EXIT
  fi
  git remote set-url origin "$remote"
  git fetch --quiet --depth=1 --filter=blob:none origin "+refs/heads/main:refs/remotes/publish/main"
  git remote set-url origin "$origin_url"
  new_main="$(git rev-parse refs/remotes/publish/main)"
  if [[ "$(git rev-parse "$new_main:data" 2>/dev/null || true)" != "$base_data" ]]; then
    echo "::error::data/ on main changed while prices were collected; not replaying older prices over it."
    exit 1
  fi
  # New main with only its data/ entry swapped for ours. Pure tree plumbing: the sparse, blob-less
  # checkout never needs the files outside data/, and the remote already has all of them.
  tree="$(git ls-tree "$new_main" | while IFS=$'\t' read -r meta path; do
    if [[ "$path" == data ]]; then meta="${meta% *} $our_data"; fi
    printf '%s\t%s\n' "$meta" "$path"
  done | git mktree --missing)"
  ours="$(git commit-tree "$tree" -p "$new_main" -m "$message")"
  echo "::notice::main moved during collection without touching data/; retrying on top of ${new_main:0:7}."
done

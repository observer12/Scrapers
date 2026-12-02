#!/usr/bin/env bash
# Regenerates the hash-locked Python requirements from their .in files, for the Python CI uses (3.12).
#
# Why locks with hashes: this repository's scrape job runs code from PyPI while holding a credential. With hashes,
# pip installs only the exact files whose SHA-256 is listed, so a newly published malicious release changes
# nothing until a person reviews and commits the new lock. Upgrades are deliberate: run this, read the diff, commit.
#
#   bash scripts/lock_python.sh     # needs: pip install uv
#
# CI does not re-resolve; it runs `python scripts/check_lock.py`, an offline completeness check.
set -euo pipefail
cd "$(dirname "$0")/.."
for pair in "scraper/requirements.in scraper/requirements.txt" "scraper/requirements-dev.in scraper/requirements-dev.txt"; do
  read -r in out <<<"$pair"
  uv pip compile "$in" --python-version 3.12 --generate-hashes --quiet --upgrade -o "$out"
  echo "locked $out"
done

#!/usr/bin/env python3
"""Packages what a scrape changed into one bundle, for the private repository to ingest.

This repository is public and holds NO credential that can write to the private one. A scrape produces a working
copy of data/; this script compares it with the baseline the scrape started from and writes only the files that
changed, plus a manifest (the baseline's commit and every file's SHA-256), as a gzip tar. The workflow then
encrypts it to the private repository's public key and attests where it came from. The private repository decides
what to accept (scripts/ingest_prices.py there is the authority; the ALLOWED list below only keeps this side from
sending files that would be refused).

    python scripts/make_bundle.py --baseline pc-graph/data --candidate data --base-commit <sha> --run-id 123 --out bundle.tar.gz

Exit code 0: bundle written. 3: nothing changed, nothing written (not an error).
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import sys
import tarfile
from pathlib import Path

ALLOWED = [
    re.compile(r"^(catalog|meta|status|fx|tiers)\.json$"),
    re.compile(r"^history/[a-z0-9][a-z0-9._-]{0,150}\.json$"),
    re.compile(r"^(pages|discovered)/[a-z0-9][a-z0-9_-]{0,40}\.json$"),
    re.compile(r"^listings/\d{4}/\d{2}/\d{2}/[a-z0-9][a-z0-9_-]{0,40}\.json\.gz$"),
]
SHA40 = re.compile(r"^[0-9a-f]{40}$")


def changed_files(baseline: Path, candidate: Path) -> tuple[dict[str, bytes], int]:
    """({path: bytes} of allowed files that are new or different, count of files skipped as not allowed)."""
    out: dict[str, bytes] = {}
    skipped = 0
    for f in sorted(p for p in candidate.rglob("*") if p.is_file() and not p.is_symlink()):
        rel = f.relative_to(candidate).as_posix()
        if not any(a.match(rel) for a in ALLOWED):
            skipped += 1
            continue
        data = f.read_bytes()
        old = baseline / rel
        if not old.is_file() or old.read_bytes() != data:
            out[rel] = data
    return out, skipped


def build(files: dict[str, bytes], base_commit: str, run_id: str, run_at: str = "") -> bytes:
    """A deterministic gzip tar: the same files always give the same bytes."""
    if not SHA40.match(base_commit):
        raise ValueError("base_commit must be a full 40-hex commit id")
    manifest = {"version": 1, "base_commit": base_commit, "run_id": str(run_id), "run_at": run_at,
                "files": {p: hashlib.sha256(b).hexdigest() for p, b in sorted(files.items())}}
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w") as tar:
        def add(name: str, data: bytes) -> None:
            info = tarfile.TarInfo(name)
            info.size, info.mtime, info.mode, info.uid, info.gid, info.uname, info.gname = len(data), 0, 0o644, 0, 0, "", ""
            tar.addfile(info, io.BytesIO(data))
        add("MANIFEST.json", json.dumps(manifest, sort_keys=True, indent=1).encode())
        for path, data in sorted(files.items()):
            add(f"files/{path}", data)
    import gzip
    out = io.BytesIO()
    with gzip.GzipFile(fileobj=out, mode="wb", mtime=0) as gz:
        gz.write(raw.getvalue())
    return out.getvalue()


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline", required=True, type=Path)
    ap.add_argument("--candidate", required=True, type=Path)
    ap.add_argument("--base-commit", required=True)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--run-at", default="")
    ap.add_argument("--out", required=True, type=Path)
    a = ap.parse_args(argv)
    files, skipped = changed_files(a.baseline, a.candidate)
    if not files:
        print("Nothing changed; no bundle written.")
        return 3
    a.out.write_bytes(build(files, a.base_commit, a.run_id, a.run_at))
    print(f"Bundle: {len(files)} changed files ({skipped} files in the working copy are not publishable and were left out), "
          f"{a.out.stat().st_size} bytes.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

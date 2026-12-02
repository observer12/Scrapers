#!/usr/bin/env python3
"""Offline check that every Python lock file is a real, complete, hash-locked lock of its .in file.

A lock that silently lost its hashes, or that is missing something its .in asks for, would let pip fall back to
unverified installs. This runs in CI and needs no network.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAIRS = [
    ("scraper/requirements.in", "scraper/requirements.txt"),
    ("scraper/requirements-dev.in", "scraper/requirements-dev.txt"),
]
NAME = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)")


def norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def wanted(in_text: str) -> set[str]:
    out = set()
    for line in in_text.splitlines():
        line = line.split("#", 1)[0].strip()
        if line and not line.startswith(("-", "git+", "http")):
            m = NAME.match(line)
            if m:
                out.add(norm(m.group(1)))
    return out


def entries(lock_text: str) -> dict[str, tuple[str, int]]:
    """name -> (version, number of hashes) for each pinned requirement in a pip-compile style lock."""
    out: dict[str, tuple[str, int]] = {}
    blocks = re.split(r"\n(?=[A-Za-z0-9])", lock_text.replace("\\\n", "\n"))
    for block in blocks:
        first = block.strip().splitlines()[0] if block.strip() else ""
        m = re.match(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==([^\s;]+)", first)
        if m:
            out[norm(m.group(1))] = (m.group(2), len(re.findall(r"--hash=sha256:[0-9a-f]{64}", block)))
    return out


def check(in_text: str, lock_text: str) -> list[str]:
    problems = []
    got = entries(lock_text)
    if not got:
        return ["the lock pins nothing"]
    for name in sorted(wanted(in_text) - got.keys()):
        problems.append(f"{name} is in the .in file but not in the lock")
    for name, (version, hashes) in sorted(got.items()):
        if hashes == 0:
            problems.append(f"{name}=={version} has no hashes")
    return problems


def main() -> int:
    bad = 0
    for in_name, lock_name in PAIRS:
        in_path, lock_path = ROOT / in_name, ROOT / lock_name
        if not in_path.exists() or not lock_path.exists():
            print(f"::error::{lock_name}: missing (run scripts/lock_python.sh)")
            bad += 1
            continue
        for p in check(in_path.read_text(encoding="utf-8"), lock_path.read_text(encoding="utf-8")):
            print(f"::error::{lock_name}: {p}")
            bad += 1
    print(f"{bad} lock problem(s) in {len(PAIRS)} lock files.")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

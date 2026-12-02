#!/usr/bin/env python3
"""Keeps every GitHub Action in .github/workflows pinned to a full commit SHA.

Why: `uses: actions/checkout@v4` runs whatever the tag points at TODAY. If an action's repository or a
maintainer account is compromised (it has happened to widely used actions), a moved tag runs the attacker's
code in OUR workflow, with OUR secrets. A full commit SHA cannot be moved. Dependabot (.github/dependabot.yml)
then proposes reviewed upgrades, so pinning does not mean going stale.

    python scripts/pin_actions.py --check     fail (exit 1) if any `uses:` is not a full SHA. No network. Runs in CI.
    python scripts/pin_actions.py --fix       rewrite tags to `@<sha> # <tag>` (needs network: git ls-remote).

Only the tag-to-SHA lookup touches the network, and only read-only (`git ls-remote`).
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

GITHUB = Path(__file__).resolve().parent.parent / ".github"
WORKFLOWS = GITHUB / "workflows"


def targets() -> list[Path]:
    """Workflow files and local composite actions: both can `uses:` a third-party action."""
    return sorted([*WORKFLOWS.glob("*.y*ml"), *(GITHUB / "actions").glob("*/action.y*ml")])
USES = re.compile(r"^(?P<lead>\s*(?:-\s+)?uses:\s*)(?P<repo>[\w.-]+/[\w./-]+)@(?P<ref>[^\s#]+)(?P<tail>.*)$")
FULL_SHA = re.compile(r"^[0-9a-f]{40}$")
SEMVER = re.compile(r"^v?(\d+)(?:\.(\d+))?(?:\.(\d+))?$")


def parse_uses(line: str):
    """(lead, repo, ref, tail) for a `uses:` line of a third-party action, else None (local ./ paths, docker://)."""
    m = USES.match(line.rstrip("\n"))
    if not m or m["repo"].startswith(("./", "docker:")):
        return None
    return m["lead"], m["repo"], m["ref"], m["tail"]


def unpinned(text: str) -> list[tuple[int, str]]:
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        parsed = parse_uses(line)
        if parsed and not FULL_SHA.match(parsed[2]):
            out.append((n, f"{parsed[1]}@{parsed[2]}"))
    return out


def pick_tag(want: str, tags: dict[str, str]) -> tuple[str, str] | None:
    """The (tag, sha) that `want` means: an exact tag, or the highest release inside a floating one (v4 -> v4.2.2)."""
    if want in tags:
        return want, tags[want]
    m = SEMVER.match(want)
    if not m:
        return None
    wanted = tuple(int(x) for x in m.groups() if x is not None)
    best = None
    for tag, sha in tags.items():
        t = SEMVER.match(tag)
        if not t or t.group(3) is None:
            continue  # only full releases (vX.Y.Z), never previews or floating tags
        parts = tuple(int(x) for x in t.groups())
        if parts[: len(wanted)] == wanted and (best is None or parts > best[0]):
            best = (parts, tag, sha)
    return (best[1], best[2]) if best else None


def precise_label(sha: str, tags: dict[str, str], fallback: str) -> str:
    """The exact release (vX.Y.Z, highest if several) that `sha` is, so a pin reads `# v4.3.1` and not `# v4`."""
    best = None
    for tag, tsha in tags.items():
        m = SEMVER.match(tag)
        if tsha == sha and m and m.group(3) is not None:
            parts = tuple(int(x) for x in m.groups())
            if best is None or parts > best[0]:
                best = (parts, tag)
    return best[1] if best else fallback


def remote_tags(repo: str) -> dict[str, str]:
    out = subprocess.run(["git", "ls-remote", "--tags", f"https://github.com/{repo}"], capture_output=True, text=True, timeout=60, check=True).stdout
    tags: dict[str, str] = {}
    for line in out.splitlines():
        sha, ref = line.split("\t")
        name = ref.removeprefix("refs/tags/")
        if name.endswith("^{}"):
            tags[name[:-3]] = sha  # annotated tag: the commit it points at wins over the tag object
        else:
            tags.setdefault(name, sha)
    return tags


def fix(text: str, cache: dict[str, dict[str, str]]) -> str:
    lines = []
    for line in text.splitlines(keepends=True):
        parsed = parse_uses(line)
        if parsed:
            lead, repo, ref, tail = parsed
            floating = re.fullmatch(r"\s*#\s*(v\d+(?:\.\d+)?)\s*", tail)
            if not FULL_SHA.match(ref) or floating:  # unpinned, or pinned with a vague comment
                if repo not in cache:
                    cache[repo] = remote_tags(repo)
                if FULL_SHA.match(ref):
                    line = f"{lead}{repo}@{ref} # {precise_label(ref, cache[repo], floating.group(1))}\n"
                else:
                    picked = pick_tag(ref, cache[repo])
                    if not picked:
                        raise SystemExit(f"cannot resolve {repo}@{ref}")
                    tag, sha = picked
                    line = f"{lead}{repo}@{sha} # {precise_label(sha, cache[repo], tag)}\n"
        lines.append(line)
    return "".join(lines)


def main(argv: list[str]) -> int:
    mode = argv[1] if len(argv) > 1 else "--check"
    files = targets()
    if mode == "--check":
        bad = [(str(f.relative_to(GITHUB.parent)), n, ref) for f in files for n, ref in unpinned(f.read_text(encoding="utf-8"))]
        for name, n, ref in bad:
            print(f"::error file={name},line={n}::{ref} is not pinned to a commit SHA (run scripts/pin_actions.py --fix)")
        print(f"{len(bad)} unpinned action reference(s) in {len(files)} workflow files.")
        return 1 if bad else 0
    if mode == "--fix":
        cache: dict[str, dict[str, str]] = {}
        for f in files:
            old = f.read_text(encoding="utf-8")
            new = fix(old, cache)
            if new != old:
                f.write_text(new, encoding="utf-8")
                print(f"pinned {f.name}")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))

"""scripts/legacy_push.sh against a local bare repository standing in for pc-graph.

The checkout is made the way the workflow makes it (depth 1, blob-less, sparse to data/), so the retry's
tree plumbing is tested on the same kind of repository it meets on GitHub.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "legacy_push.sh"
BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(BASH is None or shutil.which("git") is None, reason="needs bash and git")

ENV = {
    **os.environ,
    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com",
    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
}


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, env=ENV, check=True, capture_output=True, text=True).stdout.strip()


def write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture()
def repos(tmp_path: Path):
    remote = tmp_path / "remote.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(remote))
    git(remote, "config", "uploadpack.allowFilter", "true")
    seed = tmp_path / "seed"
    git(tmp_path, "clone", "-q", remote.as_uri(), str(seed))
    write(seed, "data/prices.json", "old\n")
    write(seed, "web/app.js", "v1\n")
    git(seed, "add", "-A")
    git(seed, "commit", "-q", "-m", "seed")
    git(seed, "push", "-q", "origin", "HEAD:main")

    run = tmp_path / "run"
    git(tmp_path, "clone", "-q", "--depth=1", "--filter=blob:none", "--sparse", remote.as_uri(), str(run))
    git(run, "sparse-checkout", "set", "data")
    # As in the workflow: origin (the promisor remote of this blob-less checkout) cannot be reached without
    # credentials; only the URL handed to the script can. 3 Dec 2026 failed exactly here.
    git(run, "remote", "set-url", "origin", (tmp_path / "no-credentials.git").as_uri())
    return remote, seed, run


def push(run: Path, remote: Path) -> subprocess.CompletedProcess:
    return subprocess.run([BASH, str(SCRIPT), remote.as_uri(), "Prices test"], cwd=run, env=ENV,
                          capture_output=True, text=True)


def remote_file(remote: Path, rel: str) -> str:
    return git(remote, "show", f"main:{rel}")


def other_writer(seed: Path, rel: str, text: str) -> None:
    git(seed, "pull", "-q", "--ff-only", "origin", "main")
    write(seed, rel, text)
    git(seed, "commit", "-q", "-am", f"other writer: {rel}")
    git(seed, "push", "-q", "origin", "HEAD:main")


def test_plain_push(repos):
    remote, _, run = repos
    write(run, "data/prices.json", "new\n")
    result = push(run, remote)
    assert result.returncode == 0, result.stderr
    assert remote_file(remote, "data/prices.json") == "new"


def test_no_changes_makes_no_commit(repos):
    remote, _, run = repos
    before = git(remote, "rev-parse", "main")
    result = push(run, remote)
    assert result.returncode == 0, result.stderr
    assert git(remote, "rev-parse", "main") == before


def test_retries_when_main_moved_outside_data(repos):
    remote, seed, run = repos
    write(run, "data/prices.json", "new\n")
    other_writer(seed, "web/app.js", "v2\n")  # what happened on 2 Dec: a site merge during collection
    moved = git(remote, "rev-parse", "main")
    result = push(run, remote)
    assert result.returncode == 0, result.stderr
    assert remote_file(remote, "data/prices.json") == "new"
    assert remote_file(remote, "web/app.js") == "v2"  # the other writer's work is kept
    assert git(remote, "rev-parse", "main^") == moved  # and built on, not replaced
    assert git(run, "remote", "get-url", "origin").endswith("no-credentials.git")  # credentials not left behind


def test_retry_when_main_moved_with_larger_history(repos):
    """More files and history, so the fetched pack carries deltas against objects the checkout lacks."""
    remote, seed, run = repos
    big = "".join(f"line {i} of a long file\n" for i in range(2000))
    other_writer(seed, "web/app.js", big)
    # The run starts here: its blob-less checkout knows web/app.js only by id.
    git(run, "remote", "set-url", "origin", remote.as_uri())
    git(run, "fetch", "-q", "--depth=1", "origin", "main")
    git(run, "reset", "-q", "--hard", "FETCH_HEAD")
    git(run, "remote", "set-url", "origin", (remote.parent / "no-credentials.git").as_uri())
    write(run, "data/prices.json", "new\n")
    other_writer(seed, "web/app.js", big.replace("line 7 ", "line seven "))  # small change: sent as a delta
    result = push(run, remote)
    assert result.returncode == 0, result.stdout + result.stderr
    assert remote_file(remote, "data/prices.json") == "new"


def test_refuses_when_data_changed_underneath(repos):
    remote, seed, run = repos
    write(run, "data/prices.json", "new\n")
    other_writer(seed, "data/prices.json", "newer\n")
    before = git(remote, "rev-parse", "main")
    result = push(run, remote)
    assert result.returncode == 1
    assert "not replaying" in result.stdout + result.stderr
    assert git(remote, "rev-parse", "main") == before
    assert remote_file(remote, "data/prices.json") == "newer"

import gzip
import io
import json
import sys
import tarfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import make_bundle as mb  # noqa: E402

SHA = "a" * 40


def tree(root: Path, files: dict[str, bytes]) -> Path:
    for rel, data in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    return root


def test_only_new_or_changed_publishable_files_are_included(tmp_path):
    base = tree(tmp_path / "base", {"catalog.json": b"{}", "history/a.json": b'{"x":1}', "history/same.json": b"{}"})
    cand = tree(tmp_path / "cand", {"catalog.json": b"{}", "history/a.json": b'{"x":2}', "history/same.json": b"{}",
                                    "history/new.json": b"{}", "articles_state.json": b"{}", "firestore_sync.json": b"{}",
                                    "history/UPPER.json": b"{}"})
    files, skipped = mb.changed_files(base, cand)
    assert sorted(files) == ["history/a.json", "history/new.json"]
    assert skipped == 3  # articles_state, firestore_sync, UPPER


def test_the_bundle_is_deterministic_and_readable():
    files = {"history/a.json": b'{"x":1}', "catalog.json": b"{}"}
    one, two = mb.build(files, SHA, "7"), mb.build(dict(reversed(list(files.items()))), SHA, "7")
    assert one == two
    tar = tarfile.open(fileobj=io.BytesIO(gzip.decompress(one)))
    names = [m.name for m in tar]
    assert names == ["MANIFEST.json", "files/catalog.json", "files/history/a.json"]
    manifest = json.loads(tar.extractfile("MANIFEST.json").read())
    assert manifest["version"] == 1 and manifest["base_commit"] == SHA and set(manifest["files"]) == set(files)


def test_a_base_commit_must_be_a_full_sha():
    for bad in ["main", "abc123", "", "A" * 40, "a" * 39]:
        with pytest.raises(ValueError):
            mb.build({"catalog.json": b"{}"}, bad, "1")


def test_nothing_changed_writes_nothing(tmp_path):
    base = tree(tmp_path / "b", {"catalog.json": b"{}"})
    cand = tree(tmp_path / "c", {"catalog.json": b"{}"})
    out = tmp_path / "bundle.tar.gz"
    assert mb.main(["--baseline", str(base), "--candidate", str(cand), "--base-commit", SHA, "--run-id", "1", "--out", str(out)]) == 3
    assert not out.exists()

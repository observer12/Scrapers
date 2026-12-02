import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import check_lock as cl  # noqa: E402

H = "--hash=sha256:" + "a" * 64
LOCK = f"requests==2.34.2 \\\n    {H} \\\n    {H}\nurllib3==2.8.0 \\\n    {H}\n"


def test_a_complete_lock_passes():
    assert cl.check("requests>=2.31\nurllib3  # comment\n", LOCK) == []


def test_missing_requirement_and_missing_hashes_are_caught():
    assert any("pyyaml" in p for p in cl.check("requests\npyyaml\n", LOCK))
    assert any("no hashes" in p for p in cl.check("requests\n", "requests==2.34.2\n"))
    assert cl.check("requests\n", "") == ["the lock pins nothing"]


def test_names_are_compared_the_way_pip_does():
    lock = f"curl-cffi==0.17.0 \\\n    {H}\n"
    assert cl.check("curl_cffi>=0.7\n", lock) == []


def test_every_lock_in_this_repository_is_complete():
    for in_name, lock_name in cl.PAIRS:
        problems = cl.check((cl.ROOT / in_name).read_text(), (cl.ROOT / lock_name).read_text())
        assert problems == [], (lock_name, problems)

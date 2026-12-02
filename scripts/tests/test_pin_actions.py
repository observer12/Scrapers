import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pin_actions as pa  # noqa: E402

SHA = "11bd71901bbe5b1630ceea73d27597364c9af683"


def test_unpinned_references_are_found_and_pinned_ones_are_not():
    text = f"""steps:
  - uses: actions/checkout@v4
  - uses: actions/checkout@{SHA} # v4.2.2
  - uses: ./local-action
  - uses: docker://alpine:3
    with: {{ x: 1 }}
  - name: x
    uses: actions/setup-node@v4
"""
    assert pa.unpinned(text) == [(2, "actions/checkout@v4"), (8, "actions/setup-node@v4")]


def test_a_floating_major_means_its_highest_full_release_not_a_preview():
    tags = {"v4": "a" * 40, "v4.1.0": "b" * 40, "v4.2.2": "c" * 40, "v4.10.0": "d" * 40, "v4.3.0-beta": "e" * 40, "v5.0.0": "f" * 40}
    assert pa.pick_tag("v4", tags) == ("v4", "a" * 40)  # an exact tag wins ...
    tags.pop("v4")
    assert pa.pick_tag("v4", tags) == ("v4.10.0", "d" * 40)  # ... else numeric, not alphabetical: 4.10 > 4.2
    assert pa.pick_tag("v4.2", tags) == ("v4.2.2", "c" * 40)
    assert pa.pick_tag("v9", tags) is None
    assert pa.pick_tag("main", tags) is None


def test_fix_rewrites_the_line_keeping_indentation_and_leaves_pinned_lines():
    cache = {"actions/checkout": {"v4.2.2": SHA}}
    out = pa.fix(f"      - uses: actions/checkout@v4.2.2\n      - uses: actions/checkout@{SHA} # keep\n", cache)
    assert out == f"      - uses: actions/checkout@{SHA} # v4.2.2\n      - uses: actions/checkout@{SHA} # keep\n"


def test_a_pin_is_labelled_with_the_exact_release_it_is():
    tags = {"v4": SHA, "v4.2.1": "b" * 40, "v4.2.2": SHA}
    assert pa.precise_label(SHA, tags, "v4") == "v4.2.2"
    assert pa.precise_label("d" * 40, tags, "v4") == "v4"
    out = pa.fix(f"  - uses: actions/checkout@{SHA} # v4\n", {"actions/checkout": tags})
    assert out == f"  - uses: actions/checkout@{SHA} # v4.2.2\n"


def test_every_workflow_in_this_repository_is_pinned():
    bad = [(f.name, n, ref) for f in pa.targets() for n, ref in pa.unpinned(f.read_text(encoding="utf-8"))]
    assert bad == []
